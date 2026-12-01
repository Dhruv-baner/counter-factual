"""Local preview of the website and the upload service together. Usage: python tools/dev_server.py [port]"""
import pathlib
import sys

import uvicorn

ROOT = pathlib.Path(__file__).resolve().parent.parent
if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8000
    print(f"http://localhost:{port}")
    uvicorn.run("app:app", host="127.0.0.1", port=port, log_level="warning", app_dir=str(ROOT))
