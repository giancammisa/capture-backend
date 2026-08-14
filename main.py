"""
Capture — backend FastAPI (login Spotify + salvataggio brani).
Avvio locale:  uvicorn main:app --reload
"""
import os

# In locale carica le variabili da .env (in produzione le inietta Railway/Render).
try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

# NB: importato DOPO load_dotenv, perché legge le variabili all'import.
from spotify_auth import router as spotify_router

app = FastAPI(title="Capture backend")

# Origin della PWA (Vercel). In produzione metti l'URL esatto, non "*".
# Puoi elencarne più d'uno separati da virgola nella variabile ALLOWED_ORIGINS.
origins = os.environ.get("ALLOWED_ORIGINS", "https://capture-tuo.vercel.app").split(",")

app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in origins],
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
    allow_credentials=False,
)


@app.get("/")
def health():
    return {"ok": True, "service": "capture-backend"}


app.include_router(spotify_router)
