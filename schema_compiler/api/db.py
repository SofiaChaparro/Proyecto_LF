import os
from typing import Optional

import certifi
from dotenv import load_dotenv
from pymongo import MongoClient
from pymongo.database import Database
from pymongo.server_api import ServerApi

load_dotenv()

_client: Optional[MongoClient] = None


def get_mongo_client() -> MongoClient:
    global _client
    if _client is None:
        uri = os.getenv("MONGODB_URI")
        if not uri:
            raise RuntimeError("Falta la variable de entorno MONGODB_URI en el archivo .env")
        _client = MongoClient(
            uri,
            server_api=ServerApi("1"),
            tlsCAFile=certifi.where(),
            serverSelectionTimeoutMS=5000,
        )
    return _client


def get_database() -> Database:
    db_name = os.getenv("MONGODB_DB_NAME", "dpda_schema_compiler")
    return get_mongo_client()[db_name]


def close_mongo_client() -> None:
    global _client
    if _client is not None:
        _client.close()
        _client = None


def ping_database() -> tuple[bool, str]:
    try:
        client = get_mongo_client()
        client.admin.command("ping")
        return True, "Conectado a MongoDB Atlas"
    except Exception as exc:
        return False, str(exc)
