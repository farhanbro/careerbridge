-- CareerBridge BRAC - Pure MySQL 8+ / MariaDB Schema (EER Inheritance & Weak Entity)
-- Executed directly by setup_db.py using PyMySQL (no ORM).

CREATE TABLE IF NOT EXISTS `user` (
    user_id INT AUTO_INCREMENT PRIMARY KEY,
    email VARCHAR(255) NOT NULL UNIQUE,
    password_hash VARCHAR(255) NOT NULL,
    role ENUM('STUDENT', 'COMPANY', 'ADMIN') NOT NULL,
    status ENUM('ACTIVE', 'PENDING', 'SUSPENDED') NOT NULL DEFAULT 'ACTIVE',
    email_notifications TINYINT(1) NOT NULL DEFAULT 1,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    INDEX idx_user_email (email),
    INDEX idx_user_role_status (role, status)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS `student` (
    student_id INT PRIMARY KEY,
    brac_id VARCHAR(32) NOT NULL UNIQUE,
    full_name VARCHAR(150) NOT NULL,
    department VARCHAR(100) NOT NULL,
    cgpa DECIMAL(3, 2) NOT NULL DEFAULT 0.00,
    experience_years DECIMAL(3, 1) NOT NULL DEFAULT 0.0,
    skills JSON NOT NULL,
    phone VARCHAR(30) NULL,
    bio TEXT NULL,
    INDEX idx_student_brac_id (brac_id),
    CONSTRAINT chk_student_cgpa CHECK (cgpa >= 0.00 AND cgpa <= 4.00),
    CONSTRAINT chk_student_exp CHECK (experience_years >= 0.0),
    CONSTRAINT fk_student_user
        FOREIGN KEY (student_id) REFERENCES `user`(user_id)
        ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS `company` (
    company_id INT PRIMARY KEY,
    company_name VARCHAR(180) NOT NULL,
    industry VARCHAR(120) NOT NULL,
    website VARCHAR(255) NULL,
    description TEXT NULL,
    is_verified TINYINT(1) NOT NULL DEFAULT 0,
    INDEX idx_company_verified (is_verified),
    CONSTRAINT fk_company_user
        FOREIGN KEY (company_id) REFERENCES `user`(user_id)
        ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS `admin` (
    admin_id INT PRIMARY KEY,
    full_name VARCHAR(150) NOT NULL,
    admin_level VARCHAR(60) NOT NULL DEFAULT 'SYSTEM_ADMIN',
    CONSTRAINT fk_admin_user
        FOREIGN KEY (admin_id) REFERENCES `user`(user_id)
        ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS `opportunity` (
    opportunity_id INT AUTO_INCREMENT PRIMARY KEY,
    company_id INT NOT NULL,
    title VARCHAR(180) NOT NULL,
    type ENUM('INTERNSHIP', 'FULL_TIME', 'PART_TIME') NOT NULL,
    description TEXT NOT NULL,
    min_cgpa DECIMAL(3, 2) NOT NULL DEFAULT 0.00,
    required_exp DECIMAL(3, 1) NOT NULL DEFAULT 0.0,
    required_skills JSON NOT NULL,
    deadline DATE NOT NULL,
    status ENUM('OPEN', 'CLOSED') NOT NULL DEFAULT 'OPEN',
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    INDEX idx_opportunity_company (company_id),
    INDEX idx_opportunity_status_type (status, type),
    CONSTRAINT chk_opp_cgpa CHECK (min_cgpa >= 0.00 AND min_cgpa <= 4.00),
    CONSTRAINT chk_opp_exp CHECK (required_exp >= 0.0),
    CONSTRAINT fk_opportunity_company
        FOREIGN KEY (company_id) REFERENCES `company`(company_id)
        ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS `application` (
    application_id INT AUTO_INCREMENT PRIMARY KEY,
    student_id INT NOT NULL,
    opportunity_id INT NOT NULL,
    status ENUM('PENDING', 'SHORTLISTED', 'INTERVIEW_SCHEDULED', 'ACCEPTED', 'REJECTED') NOT NULL DEFAULT 'PENDING',
    applied_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE KEY uq_student_opportunity (student_id, opportunity_id),
    INDEX idx_app_student (student_id),
    INDEX idx_app_opportunity (opportunity_id),
    INDEX idx_app_status (status),
    CONSTRAINT fk_application_student
        FOREIGN KEY (student_id) REFERENCES `student`(student_id)
        ON DELETE CASCADE,
    CONSTRAINT fk_application_opportunity
        FOREIGN KEY (opportunity_id) REFERENCES `opportunity`(opportunity_id)
        ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS `eligibility_review` (
    review_id INT AUTO_INCREMENT PRIMARY KEY,
    application_id INT NOT NULL UNIQUE,
    cgpa_score DECIMAL(5, 2) NOT NULL,
    skill_match_pct DECIMAL(5, 2) NOT NULL,
    exp_score DECIMAL(5, 2) NOT NULL,
    probability_score DECIMAL(5, 2) NOT NULL,
    remarks TEXT NOT NULL,
    evaluated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_review_application
        FOREIGN KEY (application_id) REFERENCES `application`(application_id)
        ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS `interview` (
    interview_id INT AUTO_INCREMENT PRIMARY KEY,
    application_id INT NOT NULL UNIQUE,
    interview_date DATE NOT NULL,
    time_slot VARCHAR(40) NOT NULL,
    format ENUM('ONLINE', 'ON_CAMPUS') NOT NULL,
    location_or_link VARCHAR(255) NOT NULL,
    confirmation_status ENUM('PENDING', 'CONFIRMED', 'RESCHEDULE_REQUESTED') NOT NULL DEFAULT 'PENDING',
    INDEX idx_interview_date_slot (interview_date, time_slot),
    CONSTRAINT fk_interview_application
        FOREIGN KEY (application_id) REFERENCES `application`(application_id)
        ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS `notification` (
    notification_id INT AUTO_INCREMENT PRIMARY KEY,
    user_id INT NOT NULL,
    title VARCHAR(180) NOT NULL,
    message TEXT NOT NULL,
    is_read TINYINT(1) NOT NULL DEFAULT 0,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    INDEX idx_notification_user_read (user_id, is_read),
    CONSTRAINT fk_notification_user
        FOREIGN KEY (user_id) REFERENCES `user`(user_id)
        ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- User-to-User Chat / Messaging table
CREATE TABLE IF NOT EXISTS `message` (
    message_id INT AUTO_INCREMENT PRIMARY KEY,
    sender_id INT NOT NULL,
    receiver_id INT NOT NULL,
    body TEXT NOT NULL,
    is_read BOOLEAN NOT NULL DEFAULT FALSE,
    sent_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    INDEX idx_message_pair (sender_id, receiver_id, sent_at),
    CONSTRAINT fk_message_sender
        FOREIGN KEY (sender_id) REFERENCES `user`(user_id)
        ON DELETE CASCADE,
    CONSTRAINT fk_message_receiver
        FOREIGN KEY (receiver_id) REFERENCES `user`(user_id)
        ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
