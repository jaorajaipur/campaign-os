# wsgi.py - entry point for gunicorn and PythonAnywhere
from jain_engine_v2 import app

if __name__ == "__main__":
    app.run()
