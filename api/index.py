"""Vercel serverless entry point — wraps the FastAPI app with Mangum."""
import sys
from pathlib import Path

# Add backend/ to the import path so we can import the FastAPI app and its modules.
backend_dir = str(Path(__file__).resolve().parent.parent / "backend")
if backend_dir not in sys.path:
    sys.path.insert(0, backend_dir)

from main import app  # noqa: E402
from mangum import Mangum  # noqa: E402

handler = Mangum(app, lifespan="off")
