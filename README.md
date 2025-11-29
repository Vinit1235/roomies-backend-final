# 🏠 Roomies - Student Housing Platform

**Roomies** is a comprehensive student housing platform that connects students with verified room listings near their colleges. The platform features AI-powered roommate matching, flash deals, safety audits, and an intelligent chatbot to help students find their perfect accommodation.

---

## 🌟 Key Features

### For Students
- 🔍 **Smart Search & Discovery** - Advanced search with voice input support
- 🤖 **AI Chatbot** - Semantic search-powered assistant using Gemini AI
- 🎯 **Roommate Matching** - Tag-based compatibility matching algorithm
- ⚡ **Flash Deals** - 24-hour limited-time offers with animated map markers
- 💳 **Partial Payment Booking** - Book rooms with just ₹999 advance payment
- 💰 **Referral System** - Earn ₹200 wallet credits for referring friends
- 🛡️ **Safety First** - 10-point safety audit scoring for all properties
- 🌱 **Carbon Savings** - Track your environmental impact
- 📱 **PWA Support** - Install as a native app with offline capabilities
- 🎙️ **Voice Search** - Hands-free property discovery
- ✅ **Easy Verification** - AI-powered document verification using EasyOCR & OpenCV

### For Room Owners
- 📝 **Easy Listing Management** - Simple interface to list properties
- 💎 **Owner Pro Subscription** - ₹199/month for premium features
- ⚡ **Flash Deal Creation** - Create 24-hour flash deals (₹29 fee)
- 📊 **Advanced Analytics** - Track views, bookings, and revenue
- 🍽️ **Mess Menu Management** - Upload weekly mess menus with images
- 🔒 **KYC Verification** - Automated verification system
- 📧 **Automatic Notifications** - Email/SMS alerts for bookings

### For Administrators
- 📊 **Revenue Analytics Dashboard** - Real-time revenue tracking
- 👥 **User Management** - Manage students, owners, and verifications
- 💼 **Booking Management** - Track all bookings and payments
- 📈 **Data Export** - Export analytics to Excel

---

## 🛠️ Tech Stack

### Backend
- **Framework**: Flask 3.0.0
- **Database**: SQLAlchemy with SQLite (dev) / PostgreSQL (production)
- **Authentication**: Flask-Login with Bcrypt password hashing
- **AI/ML**:
  - Google Gemini API (chatbot)
  - Sentence Transformers (semantic search)
  - FAISS (vector similarity search)
  - EasyOCR (document verification)
  - OpenCV (image processing)

### Frontend
- **Maps**: Leaflet.js with OpenStreetMap
- **PWA**: Service Workers for offline support
- **Voice**: Web Speech API
- **UI**: Responsive design with vanilla CSS

### Payment Integration
- **Razorpay**: For booking payments
- **Stripe**: For subscriptions

### Services
- **Twilio**: SMS/Email notifications
- **n8n**: Cloud verification webhook support
- **NewsAPI/RSS**: College news feed integration

---

## 📦 Installation

### Prerequisites
- Python 3.8+
- pip
- Virtual environment (recommended)

### Step 1: Clone the Repository
```bash
git clone <repository-url>
cd roomies-demo_Fix
```

### Step 2: Create Virtual Environment
```bash
python -m venv venv

# Windows
venv\Scripts\activate

# Linux/Mac
source venv/bin/activate
```

### Step 3: Install Dependencies
```bash
pip install -r requirements.txt
```

### Step 4: Environment Configuration
Create a `.env` file in the root directory:
```env
# Flask Configuration
SECRET_KEY=your-secret-key-here
DATABASE_URL=sqlite:///roomies.db

# Google Gemini API
GEMINI_API_KEY=your-gemini-api-key

# Payment Gateways (Optional)
RAZORPAY_KEY_ID=your-razorpay-key
RAZORPAY_KEY_SECRET=your-razorpay-secret
STRIPE_API_KEY=your-stripe-key

# Notifications (Optional)
TWILIO_ACCOUNT_SID=your-twilio-sid
TWILIO_AUTH_TOKEN=your-twilio-token
TWILIO_PHONE_NUMBER=your-twilio-phone

# n8n Webhook (Optional)
N8N_WEBHOOK_URL=your-n8n-webhook-url

# Admin Credentials
ADMIN_EMAIL=admin@roomies.in
ADMIN_PASSWORD=your-admin-password
```

See `.env.example` for a complete template.

### Step 5: Database Setup
```bash
# Initialize database
python setup_db.py

# Create admin user
python create_admin.py

# (Optional) Populate with sample data
python populate_real_data.py
```

### Step 6: Run the Application
```bash
python app.py
```

The application will be available at `http://localhost:5000`

---

## 📚 Project Structure

```
roomies-demo_Fix/
├── app.py                      # Main Flask application
├── requirements.txt            # Python dependencies
├── .env                        # Environment variables (create this)
├── .env.example               # Environment template
│
├── agents/                     # AI agents
│   └── chatbot.py             # Gemini chatbot implementation
│
├── services/                   # External services
│   └── news_service.py        # College news aggregation
│
├── utils/                      # Utility modules
│   ├── verification.py        # AI verification logic
│   └── n8n_service.py         # n8n webhook integration
│
├── templates/                  # HTML templates
│   ├── index.html             # Homepage
│   ├── explore.html           # Search & map interface
│   ├── list_room.html         # Room listing form
│   ├── verify_upload.html     # Verification page
│   └── admin/                 # Admin dashboard templates
│
├── static/                     # Static assets
│   ├── css/                   # Stylesheets
│   ├── js/                    # JavaScript files
│   ├── images/                # Image assets
│   ├── manifest.json          # PWA manifest
│   └── service-worker.js      # PWA service worker
│
├── data/                       # Data files
│   └── real_data_dump.json    # Sample hostel data
│
├── instance/                   # Instance-specific files
│   └── roomies.db             # SQLite database
│
├── logs/                       # Application logs
├── uploads/                    # User uploaded files
├── exports/                    # Exported data files
│
└── docs/                       # Documentation
    ├── FEATURES.md            # Feature documentation
    ├── SETUP.md               # Setup guide
    ├── REVENUE_SYSTEM_SUMMARY.md
    └── VERIFICATION_FEATURE.md
```

---

## 🚀 Quick Start Guide

### For Developers

1. **Start the development server:**
   ```bash
   python app.py
   ```
   The app runs in debug mode by default.

2. **Access the application:**
   - Homepage: `http://localhost:5000`
   - Explore: `http://localhost:5000/explore`
   - Admin: `http://localhost:5000/admin/dashboard`

3. **Create test accounts:**
   ```bash
   python create_test_student.py
   ```

### For Students

1. **Sign up** at `/signup`
2. **Verify your account** by uploading your student ID and government ID
3. **Search for rooms** on the explore page
4. **Set up your profile** with lifestyle tags for roommate matching
5. **Book a room** with ₹999 advance payment

### For Room Owners

1. **Sign up as owner** at `/owner/signup`
2. **Complete KYC** by uploading required documents
3. **List your property** at `/list-room`
4. **Create flash deals** to promote your listing
5. **Subscribe to Owner Pro** for premium features

---

## 🔑 Key API Endpoints

### Authentication
- `POST /signup` - Student signup
- `POST /owner/signup` - Owner signup
- `POST /login` - User login
- `GET /logout` - User logout

### Room Listings
- `GET /api/rooms` - Get all rooms
- `POST /api/rooms/create` - Create new listing (owners)
- `GET /api/rooms/<id>` - Get room details
- `PUT /api/rooms/<id>` - Update listing (owners)

### Flash Deals
- `GET /api/flash-deals` - Get active flash deals
- `POST /api/flash-deals/create` - Create flash deal (₹29 fee)
- `POST /api/flash-deals/<id>/deactivate` - Deactivate deal

### Bookings
- `POST /api/bookings/create` - Book a room (₹999)
- `GET /api/bookings/my` - My bookings
- `POST /api/bookings/<id>/confirm` - Confirm payment

### Chatbot
- `POST /api/chatbot/query` - Ask chatbot a question

### Verification
- `POST /api/verification/upload` - Upload verification docs
- `GET /api/verification/status` - Check verification status

### Wallet & Referrals
- `GET /api/referrals/my-code` - Get referral code
- `POST /api/referrals/apply` - Apply referral code
- `GET /api/wallet/balance` - Check wallet balance

For complete API documentation, see [FEATURES.md](FEATURES.md).

---

## 🤖 AI Features

### 1. **Semantic Chatbot**
Uses sentence transformers and FAISS for intelligent room search:
```python
# Query example
"Find me a quiet room near IIT Delhi under 8000"
```
The chatbot understands context and provides relevant matches.

### 2. **Document Verification**
Automated verification using EasyOCR + OpenCV:
- Extracts text from student IDs
- Validates name and phone number
- Falls back to Gemini Vision API for complex cases

### 3. **Roommate Matching**
Tag-based compatibility algorithm:
- Lifestyle preferences (early_bird, night_owl)
- Dietary preferences (vegetarian, non-vegetarian)
- Personality traits (introvert, extrovert)
- Study habits and cleanliness preferences

---

## 💰 Revenue Model

### Primary Revenue Streams
1. **Owner Pro Subscriptions**: ₹199/month
2. **Flash Deal Fees**: ₹29 per deal (24-hour duration)
3. **Booking Platform Fee**: 2% of booking amount
4. **Wallet Withdrawal Fee**: 3% on withdrawals

### Analytics Tracking
All revenue is tracked in the `Analytics` table with daily breakdowns available in the admin dashboard.

---

## 🔒 Security Features

- **Password Hashing**: Bcrypt with salt
- **SQL Injection Protection**: SQLAlchemy ORM
- **CSRF Protection**: Flask-WTF
- **File Upload Validation**: Size and type restrictions
- **KYC Verification**: Mandatory for owners
- **Student Verification**: AI-powered document validation
- **HTTPS Required**: For production deployment

---

## 🧪 Testing

### Run Tests
```bash
# Test booking system
python test_booking_setup.py

# Test chatbot agent
python test_agent.py

# Test Gemini integration
python debug_gemini.py
```

### Manual Testing
See [REVENUE_TESTING_GUIDE.md](REVENUE_TESTING_GUIDE.md) for detailed testing scenarios.

---

## 📱 PWA Installation

### Desktop (Chrome/Edge)
1. Visit the website
2. Click the install icon in the address bar
3. Click "Install" in the prompt

### Mobile (Android/iOS)
1. Open in Chrome/Safari
2. Tap the menu (⋮ or ⋯)
3. Select "Add to Home Screen"
4. Tap "Add"

---

## 🌐 Deployment

### Recommended Stack
- **Hosting**: Railway, Render, or Heroku
- **Database**: PostgreSQL (managed instance)
- **File Storage**: AWS S3 or Cloudinary
- **CDN**: Cloudflare

### Environment Variables
Update `.env` with production values:
- Set `SECRET_KEY` to a strong random value
- Use PostgreSQL `DATABASE_URL`
- Add production API keys for payment gateways
- Configure HTTPS-only cookies

### Database Migration
```bash
# Export SQLite data
python export_to_excel.py

# Import to PostgreSQL
# (Use your preferred migration tool)
```

---

## 📖 Documentation

- [FEATURES.md](FEATURES.md) - Complete feature documentation
- [SETUP.md](SETUP.md) - Detailed setup instructions
- [SETUP_BOOKING_SYSTEM.md](SETUP_BOOKING_SYSTEM.md) - Booking system guide
- [VERIFICATION_FEATURE.md](VERIFICATION_FEATURE.md) - Verification system details
- [REVENUE_SYSTEM_SUMMARY.md](REVENUE_SYSTEM_SUMMARY.md) - Revenue tracking guide

---

## 🐛 Troubleshooting

### Common Issues

**Database locked errors:**
```bash
# Recreate database
python recreate_db.py
```

**Missing GEMINI_API_KEY:**
- Get API key from [Google AI Studio](https://makersuite.google.com/app/apikey)
- Add to `.env` file

**EasyOCR installation issues on Windows:**
```bash
pip install torch torchvision --index-url https://download.pytorch.org/whl/cpu
pip install easyocr
```

**FAISS installation issues:**
```bash
# Use CPU-only version
pip install faiss-cpu
```

---

## 🤝 Contributing

1. Fork the repository
2. Create a feature branch (`git checkout -b feature/amazing-feature`)
3. Commit your changes (`git commit -m 'Add amazing feature'`)
4. Push to the branch (`git push origin feature/amazing-feature`)
5. Open a Pull Request

---

## 📄 License

This project is licensed under the MIT License - see the LICENSE file for details.

---

## 👥 Team

Built with ❤️ by the Roomies team

---

## 📞 Support

- **Issues**: [GitHub Issues](https://github.com/yourusername/roomies/issues)
- **Email**: admin@roomies.in
- **Documentation**: See `/docs` folder

---

## 🎯 Roadmap

- [ ] Mobile app (React Native)
- [ ] Advanced AI recommendations
- [ ] Video property tours
- [ ] In-app messaging
- [ ] Rating and review system
- [ ] Multi-language support
- [ ] Virtual room tours with AR

---

**Version**: 1.0.0  
**Last Updated**: November 2025  
**Python**: 3.8+  
**Framework**: Flask 3.0.0
