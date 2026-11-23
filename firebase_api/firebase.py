import json
import os
from pathlib import Path

import firebase_admin
from firebase_admin import credentials, firestore


def initialize_firestore():
    try:
        firebase_admin.get_app()
    except ValueError:
        service_account_json = os.getenv("FIREBASE_SERVICE_ACCOUNT_JSON")
        service_account_path = os.getenv("GOOGLE_APPLICATION_CREDENTIALS")

        if service_account_json:
            credential = credentials.Certificate(json.loads(service_account_json))
        elif service_account_path:
            credential = credentials.Certificate(str(Path(service_account_path)))
        else:
            raise RuntimeError(
                "Set FIREBASE_SERVICE_ACCOUNT_JSON or "
                "GOOGLE_APPLICATION_CREDENTIALS before starting firebase_api."
            )

        options = {}
        project_id = os.getenv("FIREBASE_PROJECT_ID")
        if project_id:
            options["projectId"] = project_id
        firebase_admin.initialize_app(credential, options or None)

    return firestore.client()
