import numpy as np
from geopy.geocoders import Nominatim
from thefuzz import fuzz
import os
import google.generativeai as genai
import json
import re
import logging

# Configure logging
logger = logging.getLogger(__name__)

# Optional imports for Verification
try:
    import cv2
    import easyocr
    # Lazy loading: Don't initialize reader here
    reader = None
except ImportError as e:
    logger.warning(f"Verification dependencies missing ({e}). AI Verification will be disabled.")
    cv2 = None
    easyocr = None
    reader = None

# Initialize Geolocator
geolocator = Nominatim(user_agent="roomies_verification_system")

def get_easyocr_reader():
    """
    Lazy load EasyOCR reader singleton.
    """
    global reader
    if easyocr is None:
        return None
    
    if reader is None:
        try:
            logger.info("Initializing EasyOCR Reader (this may take a moment)...")
            # gpu=False for compatibility, set to True if you have CUDA
            reader = easyocr.Reader(['en'], gpu=False)
            logger.info("EasyOCR Reader initialized.")
        except Exception as e:
            logger.error(f"Failed to initialize EasyOCR: {e}")
            return None
    return reader

def extract_text_from_image(image_path):
    """
    Uses EasyOCR to extract text from an ID card image.
    Preprocesses with OpenCV for better results.
    """
    if cv2 is None:
        logger.warning("OpenCV not available. Skipping OCR.")
        return None

    ocr_reader = get_easyocr_reader()
    if ocr_reader is None:
        logger.warning("EasyOCR not available. Skipping OCR.")
        return None

    try:
        # Read image
        img = cv2.imread(image_path)
        if img is None:
            logger.error(f"Could not read image at {image_path}")
            return None

        # Preprocessing: Grayscale
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        
        # Preprocessing: Thresholding (optional, helps with high contrast text)
        # _, thresh = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)

        # Extract text
        # detail=0 returns just the list of strings
        result = ocr_reader.readtext(gray, detail=0)
        
        return " ".join(result)
    except Exception as e:
        logger.error(f"OCR Error: {e}")
        return ""

def parse_id_details_with_llm(ocr_text):
    """
    Uses Gemini to intelligently parse unstructured OCR text into JSON.
    """
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        logger.warning("Gemini API Key not found. Falling back to regex.")
        return parse_id_details_regex(ocr_text)

    try:
        genai.configure(api_key=api_key)
        model = genai.GenerativeModel('gemini-1.5-flash')
        
        prompt = f"""
        Extract the following details from this ID card text:
        1. Name
        2. Phone Number
        3. College/Institution Name
        4. Student ID / PID / Roll Number
        5. Address / Location (City, State)

        Text: "{ocr_text}"

        Return ONLY a JSON object with keys: name, phone, college, pid, address.
        If a field is not found, set it to null.
        """
        
        response = model.generate_content(prompt)
        text_response = response.text.strip()
        
        # Clean up markdown code blocks if present
        if text_response.startswith("```json"):
            text_response = text_response[7:-3]
        elif text_response.startswith("```"):
            text_response = text_response[3:-3]
        
        return json.loads(text_response)
    except Exception as e:
        logger.error(f"LLM Parsing Error: {e}")
        return parse_id_details_regex(ocr_text)

def parse_id_details_regex(text):
    """
    Fallback regex parser if LLM fails.
    """
    # Very basic extraction logic
    data = {
        "name": None,
        "phone": None,
        "college": None,
        "pid": None,
        "address": None
    }
    
    # Phone regex (simple 10 digit)
    phone_match = re.search(r'\b\d{10}\b', text)
    if phone_match:
        data["phone"] = phone_match.group(0)
        
    # PID regex (common patterns like 202X...)
    pid_match = re.search(r'\b\d{5,10}\b', text)
    if pid_match and pid_match.group(0) != data["phone"]:
        data["pid"] = pid_match.group(0)
        
    return data

def verify_location_on_map(address):
    """
    Verifies if the address exists using Geopy.
    Returns (latitude, longitude, full_address) or None.
    """
    if not address:
        return None
        
    try:
        location = geolocator.geocode(address)
        if location:
            return {
                "lat": location.latitude,
                "lon": location.longitude,
                "address": location.address
            }
    except Exception as e:
        logger.error(f"Geocoding Error: {e}")
    return None

def process_verification(image_path, user_record):
    """
    Main function to orchestrate the verification process.
    
    Args:
        image_path: Path to the uploaded ID card image.
        user_record: Database object or dict containing user's expected details.
        
    Returns:
        dict: Verification results
    """
    results = {
        "verified": False,
        "confidence": 0,
        "extracted_data": {},
        "checks": {
            "name_match": False,
            "college_match": False,
            "location_valid": False
        },
        "message": ""
    }
    
    # 1. Extract Text
    logger.info(f"Scanning image: {image_path}")
    ocr_text = extract_text_from_image(image_path)
    if not ocr_text:
        results["message"] = "Could not read text from image."
        return results
        
    logger.info(f"Extracted Text: {ocr_text[:100]}...")

    # 2. Parse Data
    extracted_data = parse_id_details_with_llm(ocr_text)
    results["extracted_data"] = extracted_data
    
    # 3. Verify Name (Fuzzy Match)
    if extracted_data.get("name") and user_record.name:
        ratio = fuzz.token_sort_ratio(extracted_data["name"], user_record.name)
        results["checks"]["name_match"] = ratio > 70  # Threshold
        logger.info(f"Name Match: {extracted_data['name']} vs {user_record.name} = {ratio}%")
    
    # 4. Verify College (Fuzzy Match) - Only if user has college attribute
    user_college = getattr(user_record, 'college', None)
    if extracted_data.get("college") and user_college:
        ratio = fuzz.token_sort_ratio(extracted_data["college"], user_college)
        results["checks"]["college_match"] = ratio > 60
        logger.info(f"College Match: {extracted_data['college']} vs {user_college} = {ratio}%")

    # 5. Verify Location
    if extracted_data.get("address"):
        loc = verify_location_on_map(extracted_data["address"])
        if loc:
            results["checks"]["location_valid"] = True
            results["extracted_data"]["geo_location"] = loc
            logger.info(f"Location Verified: {loc['address']}")
    
    # 6. Final Decision
    # We require at least Name Match AND (College Match OR Location Valid)
    if results["checks"]["name_match"] and (results["checks"]["college_match"] or results["checks"]["location_valid"]):
        results["verified"] = True
        results["confidence"] = 90
        results["message"] = "Verification Successful"
    else:
        results["message"] = "Verification Failed: Details did not match."
        
    return results
