# Capture — backend

Servizio FastAPI separato che gestisce il login Spotify (OAuth + refresh token)
e il salvataggio dei brani nella playlist "from Instagram".

```
capture-backend/
├── main.py            punto d'ingresso (CORS + router)
├── spotify_auth.py    logica OAuth Spotify + /add
├── requirements.txt   dipendenze
├── Procfile           comando di avvio per Railway/Render
└── .env.example       variabili da compilare
```

## Provare in locale

```bash
cd capture-backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env      # poi compila i valori
uvicorn main:app --reload
```

Test: apri http://localhost:8000/ → deve rispondere `{"ok": true}`.

Per il login serve un MongoDB attivo: in locale `mongodb://localhost:27017`,
oppure usa direttamente MongoDB Atlas (vedi sotto) anche in sviluppo.

## Deploy su Railway (consigliato)

1. railway.app → **New Project → Deploy from GitHub repo** (metti la cartella
   in una repo) oppure **Empty Project** e carica i file.
2. Railway rileva Python e usa il `Procfile` in automatico.
3. **Variables** → inserisci tutte quelle di `.env.example`:
   `SPOTIFY_CLIENT_ID`, `SPOTIFY_CLIENT_SECRET`, `SPOTIFY_REDIRECT_URI`,
   `FRONTEND_URL`, `ALLOWED_ORIGINS`, `APP_JWT_SECRET`, `MONGO_URL`.
4. **Settings → Networking → Generate Domain**: ottieni l'URL pubblico
   `https://…up.railway.app`.

(Render è identico: New → Web Service, build `pip install -r requirements.txt`,
start `uvicorn main:app --host 0.0.0.0 --port $PORT`.)

## MongoDB gratis (Atlas)

1. mongodb.com/atlas → crea un cluster gratuito M0.
2. Database Access → crea utente/password. Network Access → consenti 0.0.0.0/0.
3. Copia la connection string e mettila in `MONGO_URL`.

## Collega tutto

1. Nella **dashboard Spotify** (developer.spotify.com/dashboard) apri la tua app
   → Settings → **Redirect URIs** → aggiungi ESATTAMENTE il valore di
   `SPOTIFY_REDIRECT_URI` (es. `https://…up.railway.app/spotify/callback`).
2. Nella **PWA** → Impostazioni → "URL del backend" = l'URL di Railway.
3. Tocca **Collega Spotify**, autorizza, e sei operativo.

## Endpoint

- `GET  /spotify/login`     avvia il login
- `GET  /spotify/callback`  ritorno da Spotify (usato in automatico)
- `GET  /spotify/me`        stato collegamento
- `POST /spotify/add`       body `{"artist","title"}` → aggiunge alla playlist
