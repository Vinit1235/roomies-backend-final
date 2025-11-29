import feedparser
import ssl
import logging
import time

# Configure logging
logger = logging.getLogger(__name__)

class NewsService:
    def __init__(self):
        # Using Times of India Education RSS Feed as a source
        self.rss_url = "https://timesofindia.indiatimes.com/rssfeeds/913168846.cms"
        self._cache = []
        self._last_fetch_time = 0
        self._cache_duration = 300  # 5 minutes cache
        
        # Handle SSL certificate issues if any
        if hasattr(ssl, '_create_unverified_context'):
            ssl._create_default_https_context = ssl._create_unverified_context

    def get_latest_news(self, limit=5):
        current_time = time.time()
        
        # Return cached news if valid
        if self._cache and (current_time - self._last_fetch_time < self._cache_duration):
            logger.info("Returning cached news")
            return self._cache[:limit]

        try:
            logger.info(f"Fetching news from {self.rss_url}")
            feed = feedparser.parse(self.rss_url)
            news_items = []
            
            for entry in feed.entries:
                # Extract image if available (some feeds have it in media_content or summary)
                image_url = None
                if 'media_content' in entry:
                    image_url = entry.media_content[0]['url']
                
                news_items.append({
                    'title': entry.title,
                    'link': entry.link,
                    'published': entry.published,
                    'summary': entry.summary,
                    'image': image_url
                })
            
            # Update cache
            self._cache = news_items
            self._last_fetch_time = current_time
            
            return news_items[:limit]
        except Exception as e:
            logger.error(f"Error fetching news: {e}")
            # Return old cache if fetch fails, or empty list
            return self._cache[:limit] if self._cache else []
