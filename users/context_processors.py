from django.conf import settings


def firebase_web_config(request):
    config = {
        "apiKey": settings.FIREBASE_WEB_API_KEY,
        "authDomain": settings.FIREBASE_AUTH_DOMAIN,
        "projectId": settings.FIREBASE_PROJECT_ID,
        "appId": settings.FIREBASE_WEB_APP_ID,
    }
    return {
        "firebase_web_config": config,
        "firebase_web_enabled": all(config.values()),
    }
