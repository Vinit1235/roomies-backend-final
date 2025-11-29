import requests
import logging
import base64
import os

logger = logging.getLogger(__name__)

# N8N Webhook URL (Configurable)
N8N_WEBHOOK_URL = os.environ.get("N8N_WEBHOOK_URL", "http://localhost:5678/webhook-test/verified")

def trigger_n8n_verification(user_id, user_name, email, file_path):
    """
    Triggers n8n webhook for verification.
    Returns result dict if successful, None if failed (triggering fallback).
    """
    try:
        if not os.path.exists(file_path):
            logger.error(f"File not found for n8n: {file_path}")
            return None

        # Encode file to base64
        with open(file_path, "rb") as image_file:
            encoded_string = base64.b64encode(image_file.read()).decode('utf-8')
            
        # Determine mime type
        filename = os.path.basename(file_path)
        mime_type = 'image/jpeg'
        if filename.lower().endswith('.png'): mime_type = 'image/png'
        elif filename.lower().endswith('.pdf'): mime_type = 'application/pdf'
        
        document_base64 = f"data:{mime_type};base64,{encoded_string}"

        webhook_data = {
            'user_id': user_id,
            'user_name': user_name,
            'document_base64': document_base64,
            'email': email,
            'filename': filename
        }
        
        logger.info(f"🚀 Triggering n8n verification for User {user_id}...")
        # Short timeout to ensure quick fallback if n8n is down
        response = requests.post(
            N8N_WEBHOOK_URL,
            json=webhook_data,
            timeout=5 
        )
        
        if response.status_code == 200:
            logger.info(f"✅ n8n verification successful for User {user_id}")
            return response.json() # Expecting { "verified": true, "confidence": 90, ... }
        else:
            logger.warning(f"⚠️ n8n returned status {response.status_code}. Falling back...")
            return None

    except Exception as e:
        logger.error(f"❌ n8n Error: {e}. Falling back to local...")
        return None
