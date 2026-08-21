# redeploy
"""
Capture — Spotify OAuth (Authorization Code + refresh token)
============================================================
I token Spotify vivono solo qui sul server. Il frontend, dopo il login,
riceve un JWT della TUA app e lo usa come Bearer verso /spotify/add.
Il backend rinnova da solo l'access token quando scade.

Dipendenze:
    pip install fastapi uvicorn httpx motor pyjwt

Variabili d'ambiente:
    SPOTIFY_CLIENT_ID       dalla dashboard developer di Spotify
    SPOTIFY_CLIENT_SECRET   idem
    SPOTIFY_REDIRECT_URI    es. https://api.tuodominio.it/spotify/callback
                            (va registrato IDENTICO nella dashboard Spotify)
    FRONTEND_URL            es. https://capture-tuo.vercel.app
    APP_JWT_SECRET          una stringa segreta lunga a tua scelta
    MONGO_URL               es. mongodb://localhost:27017

Montaggio nel tuo main:
    from spotify_auth import router as spotify_router
    app.include_router(spotify_router)
"""

import os
import time
import base64
import secrets
import urllib.parse

import jwt
import httpx
from fastapi import APIRouter, HTTPException, Header
from fastapi.responses import RedirectResponse
from motor.motor_asyncio import AsyncIOMotorClient

# --- config ---
CLIENT_ID = os.environ["SPOTIFY_CLIENT_ID"]
CLIENT_SECRET = os.environ["SPOTIFY_CLIENT_SECRET"]
REDIRECT_URI = os.environ["SPOTIFY_REDIRECT_URI"]
FRONTEND_URL = os.environ["FRONTEND_URL"]
JWT_SECRET = os.environ["APP_JWT_SECRET"]
MONGO_URL = os.environ.get("MONGO_URL", "mongodb://localhost:27017")

SCOPES = "playlist-modify-private playlist-modify-public playlist-read-private"
PLAYLIST_NAME = "from Instagram"
AUTH_URL = "https://accounts.spotify.com/authorize"
TOKEN_URL = "https://accounts.spotify.com/api/token"
API = "https://api.spotify.com/v1"

router = APIRouter(prefix="/spotify", tags=["spotify"])
users = AsyncIOMotorClient(MONGO_URL).capture.users  # doc per utente Spotify


# ------------------------------------------------------------------ helpers
def _basic_auth() -> str:
    raw = f"{CLIENT_ID}:{CLIENT_SECRET}".encode()
    return "Basic " + base64.b64encode(raw).decode()


def _make_state() -> str:
    # state firmato con scadenza breve: anti-CSRF senza collezione extra
    return jwt.encode(
        {"n": secrets.token_urlsafe(8), "exp": int(time.time()) + 600},
        JWT_SECRET,
        algorithm="HS256",
    )


def _check_state(state: str):
    try:
        jwt.decode(state, JWT_SECRET, algorithms=["HS256"])
    except jwt.PyJWTError:
        raise HTTPException(400, "state non valido o scaduto")


def _app_token(spotify_id: str) -> str:
    # JWT della nostra app, lunga durata (30 giorni)
    return jwt.encode(
        {"sub": spotify_id, "exp": int(time.time()) + 60 * 60 * 24 * 30},
        JWT_SECRET,
        algorithm="HS256",
    )


async def _current_user(authorization: str = Header(None)) -> dict:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(401, "manca il token dell'app")
    try:
        payload = jwt.decode(authorization[7:], JWT_SECRET, algorithms=["HS256"])
    except jwt.PyJWTError:
        raise HTTPException(401, "token dell'app non valido")
    user = await users.find_one({"_id": payload["sub"]})
    if not user:
        raise HTTPException(401, "utente non collegato")
    return user


async def _fresh_access_token(user: dict) -> str:
    """Restituisce un access token valido, rinnovandolo se serve."""
    now = int(time.time())
    if user.get("access_token") and user.get("access_expires_at", 0) > now + 60:
        return user["access_token"]

    async with httpx.AsyncClient(timeout=15) as c:
        r = await c.post(
            TOKEN_URL,
            headers={"Authorization": _basic_auth()},
            data={"grant_type": "refresh_token", "refresh_token": user["refresh_token"]},
        )
    if r.status_code != 200:
        raise HTTPException(401, "refresh Spotify fallito — ricollega l'account")
    tok = r.json()

    update = {
        "access_token": tok["access_token"],
        "access_expires_at": now + tok.get("expires_in", 3600),
    }
    # Spotify a volte restituisce un nuovo refresh_token: salvalo
    if tok.get("refresh_token"):
        update["refresh_token"] = tok["refresh_token"]
    await users.update_one({"_id": user["_id"]}, {"$set": update})
    user.update(update)
    return update["access_token"]


async def _ensure_playlist(user: dict, access: str) -> str:
    if user.get("playlist_id"):
        return user["playlist_id"]

    headers = {"Authorization": f"Bearer {access}"}
    async with httpx.AsyncClient(timeout=15) as c:
        url = None  # salta la lettura, crea direttamente
        while url:
            r = await c.get(url, headers=headers)
            r.raise_for_status()
            data = r.json()
            for p in data.get("items", []):
                if p["name"] == PLAYLIST_NAME:
                    await users.update_one(
                        {"_id": user["_id"]}, {"$set": {"playlist_id": p["id"]}}
                    )
                    return p["id"]
            url = data.get("next")

        # non esiste: creala
        r = await c.post(
            f"{API}/users/{user['_id']}/playlists",
            headers=headers,
            json={
                "name": PLAYLIST_NAME,
                "public": False,
                "description": "Brani salvati dagli screenshot di Instagram \u2728",
            },
        )
        r.raise_for_status()
        pid = r.json()["id"]

    await users.update_one({"_id": user["_id"]}, {"$set": {"playlist_id": pid}})
    return pid


# ------------------------------------------------------------------ endpoints
@router.get("/login")
async def login():
    """Manda l'utente alla pagina di consenso di Spotify."""
    params = {
        "response_type": "code",
        "client_id": CLIENT_ID,
        "scope": SCOPES,
        "redirect_uri": REDIRECT_URI,
        "state": _make_state(),
    }
    return RedirectResponse(f"{AUTH_URL}?{urllib.parse.urlencode(params)}")


@router.get("/callback")
async def callback(code: str = None, state: str = None, error: str = None):
    """Spotify torna qui. Scambiamo il code, salviamo il refresh token,
    rimandiamo al frontend con il JWT dell'app nel fragment (#token=...)."""
    if error:
        return RedirectResponse(f"{FRONTEND_URL}#error={error}")
    if not code or not state:
        raise HTTPException(400, "callback incompleto")
    _check_state(state)

    async with httpx.AsyncClient(timeout=15) as c:
        r = await c.post(
            TOKEN_URL,
            headers={"Authorization": _basic_auth()},
            data={
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": REDIRECT_URI,
            },
        )
        if r.status_code != 200:
            raise HTTPException(400, "scambio code fallito")
        tok = r.json()

        me = await c.get(
            f"{API}/me", headers={"Authorization": f"Bearer {tok['access_token']}"}
        )
        me.raise_for_status()
        profile = me.json()

    spotify_id = profile["id"]
    await users.update_one(
        {"_id": spotify_id},
        {
            "$set": {
                "refresh_token": tok["refresh_token"],
                "access_token": tok["access_token"],
                "access_expires_at": int(time.time()) + tok.get("expires_in", 3600),
                "display_name": profile.get("display_name"),
            }
        },
        upsert=True,
    )

    # fragment (#) invece di query (?): non finisce nei log del server
    return RedirectResponse(f"{FRONTEND_URL}#token={_app_token(spotify_id)}")


@router.get("/me")
async def me(authorization: str = Header(None)):
    """Stato del collegamento, per la UI."""
    user = await _current_user(authorization)
    return {"connected": True, "display_name": user.get("display_name")}


@router.post("/add")
async def add(body: dict, authorization: str = Header(None)):
    """Cerca il brano e lo aggiunge alla playlist 'from Instagram'.
    Body: {"artist": "...", "title": "..."}"""
    user = await _current_user(authorization)
    artist = (body.get("artist") or "").strip()
    title = (body.get("title") or "").strip()
    if not artist or not title:
        raise HTTPException(400, "servono artist e title")

    access = await _fresh_access_token(user)
    headers = {"Authorization": f"Bearer {access}"}
    q = urllib.parse.quote(f"{artist} {title}")

    async with httpx.AsyncClient(timeout=15) as c:
        s = await c.get(f"{API}/search?q={q}&type=track&limit=1", headers=headers)
        s.raise_for_status()
        tracks = s.json().get("tracks", {}).get("items", [])
        if not tracks:
            raise HTTPException(404, "brano non trovato su Spotify")
        track = tracks[0]

        pid = await _ensure_playlist(user, access)
        add = await c.post(
            f"{API}/playlists/{pid}/tracks",
            headers=headers,
            json={"uris": [track["uri"]]},
        )
        add.raise_for_status()

    return {
        "added": True,
        "track": f"{track['artists'][0]['name']} \u2013 {track['name']}",
        "url": track["external_urls"]["spotify"],
    }
