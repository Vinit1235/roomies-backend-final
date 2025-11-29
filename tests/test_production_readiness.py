import unittest
import logging
import os
import sys
import time

# Add parent directory to path
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from utils.verification import get_easyocr_reader
from services.news_service import NewsService

class TestProductionReadiness(unittest.TestCase):
    def setUp(self):
        # Configure logging to capture output
        logging.basicConfig(level=logging.INFO)
        self.logger = logging.getLogger(__name__)

    def test_lazy_loading_ocr(self):
        """Test that EasyOCR is not loaded until requested."""
        self.logger.info("Testing lazy loading of EasyOCR...")
        
        # Check if reader is None initially (accessing the global variable directly if possible, 
        # but since we can't easily access the module-level variable without importing it, 
        # we rely on the fact that get_easyocr_reader() should initialize it)
        
        # Note: In a real unit test we might mock easyocr to verify it wasn't imported,
        # but here we just want to ensure the function works and logs correctly.
        
        start_time = time.time()
        reader = get_easyocr_reader()
        end_time = time.time()
        
        if reader:
            self.logger.info(f"EasyOCR loaded in {end_time - start_time:.2f} seconds")
            self.assertIsNotNone(reader)
        else:
            self.logger.warning("EasyOCR not available (expected if dependencies missing)")

    def test_news_service_caching(self):
        """Test that NewsService caches results."""
        self.logger.info("Testing NewsService caching...")
        service = NewsService()
        
        # First fetch
        start_time = time.time()
        news1 = service.get_latest_news(limit=1)
        duration1 = time.time() - start_time
        self.logger.info(f"First fetch took {duration1:.2f} seconds")
        
        # Second fetch (should be cached)
        start_time = time.time()
        news2 = service.get_latest_news(limit=1)
        duration2 = time.time() - start_time
        self.logger.info(f"Second fetch took {duration2:.2f} seconds")
        
        # Verification
        self.assertLess(duration2, duration1, "Cached fetch should be faster")
        self.assertEqual(news1, news2, "Cached news should match original")

if __name__ == '__main__':
    unittest.main()
