from app import app, db, Student

with app.app_context():
    if not Student.query.filter_by(email="student@roomies.in").first():
        student = Student(
            email="student@roomies.in",
            name="Test Student",
            college="IIT Bombay",
            role="student"
        )
        student.set_password("student123")
        db.session.add(student)
        db.session.commit()
        print("Test student created: student@roomies.in / student123")
    else:
        print("Test student already exists.")
