# wsgi.py - entry point for gunicorn and PythonAnywhere
from campaign_engine import app

if __name__ == "__main__":
    app.run()
