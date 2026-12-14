# RagaLearn

RagaLearn is a DBMS-focused, gamified Indian classical music learning platform for students preparing for graded examinations. It combines sequential raga lessons, database-persisted progress, secure quizzes, points, streaks, analytics, and an exam-specific leaderboard.

## Architecture

`React + Axios → Flask REST API → MySQL 8`

The MySQL database is the source of truth: points are derived from transactions, rankings are calculated dynamically using a window function, and progress, quiz answers, attempts, and streaks persist in the database.

## Included features

- JWT login and registration with hashed passwords
- Seven exact examination levels and their 14-raga syllabus
- Eight sourced learning sections and one Raga-specific listening resource per Raga, plus the preserved Basic Alankar course
- Sequential, mandatory lesson completion with database locking/progress rules
- Source-document MCQs with four verified options; backend randomly serves 10 per quiz
- Atomic quiz submission, answer-level review, attempt history endpoint, and points transactions
- Daily challenge reusing `QUESTION`, with reward-farming prevention
- Persistent, transaction-safe streak updates
- Dashboard/profile metrics and charts from MySQL-backed APIs
- Leaderboards partitioned by exam using `RANK() OVER (...)`

## Database design

There are exactly 10 core tables: `USER`, `EXAM`, `RAGA`, `RAGA_CONTENT`, `USER_CONTENT_PROGRESS`, `QUESTION`, `OPTION`, `QUIZ_ATTEMPT`, `USER_ANSWER`, and `POINTS_TRANSACTION`.

The schema is in 3NF: learning attributes are `RAGA_CONTENT` rows, points are transactions rather than a user total, and rank/progress are derived through views. SQL files provide foreign keys, check constraints, useful indexes, three analytical views, five stored procedures, and an answer-validation trigger.

## Setup

### 1. MySQL

Open PowerShell in this project folder and run the scripts in this order (enter the password when prompted):

```powershell
& 'C:\Program Files\MySQL\MySQL Server 8.0\bin\mysql.exe' -u root -p < database\schema.sql
& 'C:\Program Files\MySQL\MySQL Server 8.0\bin\mysql.exe' -u root -p < database\seed.sql
& 'C:\Program Files\MySQL\MySQL Server 8.0\bin\mysql.exe' -u root -p < database\indexes.sql
& 'C:\Program Files\MySQL\MySQL Server 8.0\bin\mysql.exe' -u root -p < database\views.sql
& 'C:\Program Files\MySQL\MySQL Server 8.0\bin\mysql.exe' -u root -p < database\procedures.sql
& 'C:\Program Files\MySQL\MySQL Server 8.0\bin\mysql.exe' -u root -p < database\triggers.sql
```

For an existing RagaLearn database, apply the teacher-role migration once, then recreate the reporting views/procedures/indexes:

```powershell
& 'C:\Program Files\MySQL\MySQL Server 8.0\bin\mysql.exe' -u root -p < database\teacher_migration.sql
& 'C:\Program Files\MySQL\MySQL Server 8.0\bin\mysql.exe' -u root -p < database\views.sql
& 'C:\Program Files\MySQL\MySQL Server 8.0\bin\mysql.exe' -u root -p < database\procedures.sql
& 'C:\Program Files\MySQL\MySQL Server 8.0\bin\mysql.exe' -u root -p < database\indexes.sql
```

Promote a trusted, existing account to teacher using MySQL (replace the email):

```sql
UPDATE `USER` SET role_id = (SELECT role_id FROM `ROLE` WHERE role_name = 'TEACHER')
WHERE email = 'teacher@example.com';
```

Import the supplied source documents next. Start with validation. Import preserves legacy lesson and question records tied to learner history, retires old lesson rows from the active path, and removes unreferenced placeholder questions.

```powershell
.\backend\.venv\Scripts\python.exe database\import_sources.py --content-docx 'C:\Users\radhika\Downloads\RagaLearn_Raga_Content_English.docx' --question-pdf 'C:\Users\radhika\Downloads\RagaLearn_Raga_MCQ_Question_Bank.pdf' --dry-run
.\backend\.venv\Scripts\python.exe database\import_sources.py --content-docx 'C:\Users\radhika\Downloads\RagaLearn_Raga_Content_English.docx' --question-pdf 'C:\Users\radhika\Downloads\RagaLearn_Raga_MCQ_Question_Bank.pdf' --apply
```

Check the seed counts:

```sql
USE ragalearn;
SELECT COUNT(*) exams FROM `EXAM`;       -- 7
SELECT COUNT(*) ragas FROM `RAGA`;       -- 14
SELECT COUNT(*) questions FROM `QUESTION`; -- 260 sourced questions (240 unique; Bhairav belongs to two exams), plus any referenced legacy history
SELECT COUNT(*) options FROM `OPTION`;     -- 1040 sourced options, plus any referenced legacy history
```

### 2. Backend

Copy `backend/.env.example` to `backend/.env` and set `DB_PASSWORD` and a strong `SECRET_KEY`. The virtual environment and its dependencies have already been created. To recreate them if necessary:

```powershell
python -m venv backend\.venv
.\backend\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
```

Start Flask:

```powershell
cd backend
.\.venv\Scripts\python.exe app.py
```

Backend URL: `http://localhost:5000` (health check: `/api/health`).

### 3. Frontend

Install Node.js LTS first—the computer currently does not have Node/npm installed. Then:

```powershell
cd frontend
Copy-Item .env.example .env
npm install
npm run dev
```

Frontend URL: normally `http://localhost:5173`.

## API reference

- Auth: `POST /api/auth/register`, `POST /api/auth/login`, `GET /api/auth/me`
- Curriculum: `GET /api/exams`, `GET /api/ragas`, `GET /api/ragas/:id/content`, `POST /api/content/:id/complete`
- Quiz: `GET /api/ragas/:id/quiz`, `POST /api/ragas/:id/quiz/submit`, `GET /api/ragas/:id/attempts`, `GET /api/attempts/:id`
- Analytics: `GET /api/dashboard`, `GET /api/profile`, `GET /api/profile/activity`
- Competition: `GET /api/leaderboard`, `GET /api/leaderboard/:examId`
- Daily: `GET /api/daily-challenge`, `POST /api/daily-challenge/submit`

All protected endpoints require `Authorization: Bearer <JWT>`.

## Suggested test flow

1. Register two users against the same exam and one against another exam.
2. Confirm their dashboard only displays ragas for their own exam.
3. Complete content in order; verify locked content cannot be skipped.
4. Complete all 11 sections, take a quiz, and inspect the stored answer analysis.
5. Take the daily challenge twice and verify the second reward is blocked.
6. Compare leaderboards to confirm users are ranked only within their own exam.

## Viva talking points

- 3NF design and derived values instead of redundant stored totals
- Foreign keys, unique constraints, composite indexes, and a validation trigger
- Views and stored procedures for reports and dashboard queries
- Window-function ranking by examination partition
- Atomic transaction used for quiz attempts, answers, points, and streak activity
- Parameterized SQL, JWT authorization, hashed passwords, and server-side score validation

## Future scope

Add teacher moderation, audio-recognition practice, scheduled daily-question rotation, richer authentic raga-specific question content, and administrator authoring tools.
