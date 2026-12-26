
import os
from pathlib import Path

from dotenv import load_dotenv
from supabase import create_client, Client


# Load the root .env file
env_path = Path(__file__).resolve().parents[2] / ".env"
load_dotenv(env_path)


# Read Supabase credentials
SUPABASE_URL = os.getenv("url")
SUPABASE_KEY = os.getenv("api")


# Validate credentials
if not SUPABASE_URL or not SUPABASE_KEY:
    raise RuntimeError("Supabase credentials are missing!")


# Create Supabase client
supabase: Client = create_client(
    SUPABASE_URL,
    SUPABASE_KEY
)


# Test database connection
def test_connection():

    try:
        result = (
            supabase
            .table("clinic")
            .select("id")
            .limit(1)
            .execute()
        )

        return {
            "connected": True,
            "message": "Database connected successfully"
        }

    except Exception as error:

        print("Database connection error:", error)

        return {
            "connected": False,
            "message": "Database connection failed"
        }
