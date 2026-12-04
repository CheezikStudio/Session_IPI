import sqlite3
from datetime import date, timedelta
from flask import Flask, render_template, request, redirect, url_for, flash

app = Flask(__name__)
app.secret_key = "super_secret_session_key"
DB_NAME = "session.db"


def get_db():
    conn = sqlite3.connect(DB_NAME)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = get_db()
    cur = conn.cursor()

    cur.executescript("""
        CREATE TABLE IF NOT EXISTS groups (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE
        );

        CREATE TABLE IF NOT EXISTS students (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            full_name TEXT NOT NULL,
            group_id INTEGER NOT NULL,
            FOREIGN KEY (group_id) REFERENCES groups(id)
        );

        CREATE TABLE IF NOT EXISTS exams (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            subject TEXT NOT NULL,
            exam_date TEXT NOT NULL,
            group_id INTEGER NOT NULL,
            FOREIGN KEY (group_id) REFERENCES groups(id)
        );

        CREATE TABLE IF NOT EXISTS grades (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            student_id INTEGER NOT NULL,
            exam_id INTEGER NOT NULL,
            grade TEXT NOT NULL CHECK(grade IN ('2', '3', '4', '5', 'Н')),
            created_at TEXT NOT NULL,
            UNIQUE(student_id, exam_id),
            FOREIGN KEY (student_id) REFERENCES students(id),
            FOREIGN KEY (exam_id) REFERENCES exams(id)
        );
    """)

    # Заполняем тестовыми данными, если база пустая
    if cur.execute("SELECT COUNT(*) FROM groups").fetchone()[0] == 0:
        today = date.today()
        yesterday = (today - timedelta(days=1)).isoformat()
        today_str = today.isoformat()
        tomorrow = (today + timedelta(days=3)).isoformat()

        cur.executemany("INSERT INTO groups (name) VALUES (?)", [("ЭПИ-111",), ("ЭПИ-112",), ("ЭПИ-113",)])

        students = [
            ("Иванов Алексей", 1), ("Смирнова Анна", 1), ("Козлов Дмитрий", 1),
            ("Петрова Мария", 2), ("Соколов Артем", 2), ("Новикова Елена", 2),
            ("Морозов Кирилл", 3), ("Волкова Дарья", 3), ("Лебедев Максим", 3)
        ]
        cur.executemany("INSERT INTO students (full_name, group_id) VALUES (?, ?)", students)

        exams = [
            ("Математический анализ", yesterday, 1),
            ("Базы данных", today_str, 1),
            ("Алгоритмы и структуры данных", tomorrow, 1),
            ("Математический анализ", yesterday, 2),
            ("Программирование на Python", today_str, 2),
            ("Математический анализ", yesterday, 3),
            ("Дискретная математика", today_str, 3),
        ]
        cur.executemany("INSERT INTO exams (subject, exam_date, group_id) VALUES (?, ?, ?)", exams)

        # Оценки за вчерашние экзамены (для наглядной аналитики)
        initial_grades = [
            (1, 1, '5', yesterday), (2, 1, '5', yesterday), (3, 1, '4', yesterday),
            (4, 4, '4', yesterday), (5, 4, '3', yesterday), (6, 4, '4', yesterday),
            (7, 6, '5', yesterday), (8, 6, '4', yesterday), (9, 6, '3', yesterday),
        ]
        cur.executemany(
            "INSERT INTO grades (student_id, exam_id, grade, created_at) VALUES (?, ?, ?, ?)",
            initial_grades
        )

    conn.commit()
    conn.close()


@app.route("/")
def index():
    conn = get_db()
    selected_group = request.args.get("group_id", type=int)
    active_tab = request.args.get("tab", "journal")
    if active_tab not in ("journal", "statistics"):
        active_tab = "journal"
    today_str = date.today().isoformat()

    groups = conn.execute("SELECT * FROM groups ORDER BY name").fetchall()
    group_ids = {group["id"] for group in groups}
    if selected_group not in group_ids and groups:
        selected_group = groups[0]["id"]

    # Экзамены выбранной группы
    exams = conn.execute(
        "SELECT * FROM exams WHERE group_id = ? ORDER BY exam_date", (selected_group,)
    ).fetchall()

    # Студенты и их оценки
    students = conn.execute(
        "SELECT * FROM students WHERE group_id = ? ORDER BY full_name", (selected_group,)
    ).fetchall()

    grades_raw = conn.execute("""
        SELECT g.student_id, g.exam_id, g.grade
        FROM grades g
        JOIN students s ON g.student_id = s.id
        WHERE s.group_id = ?
    """, (selected_group,)).fetchall()
    grades_map = {(r["student_id"], r["exam_id"]): r["grade"] for r in grades_raw}

    student_stats = []
    for student in students:
        student_grades = [grades_map.get((student["id"], exam["id"])) for exam in exams]
        numeric_grades = [int(grade) for grade in student_grades if grade in ("2", "3", "4", "5")]
        student_stats.append({
            "student": student,
            "avg_grade": round(sum(numeric_grades) / len(numeric_grades), 2) if numeric_grades else None,
            "passed_exams": sum(grade is not None for grade in student_grades),
        })

    # --- АНАЛИТИКА ПО ВСЕМ ГРУППАМ ---
    group_stats = conn.execute("""
        SELECT 
            gr.id,
            gr.name,
            ROUND(AVG(CASE WHEN g.grade IN ('2','3','4','5') THEN CAST(g.grade AS INTEGER) END), 2) as avg_grade,
            COUNT(g.id) as total_grades,
            SUM(CASE WHEN g.grade = '5' THEN 1 ELSE 0 END) as count_5,
            SUM(CASE WHEN g.grade = '4' THEN 1 ELSE 0 END) as count_4,
            SUM(CASE WHEN g.grade = '3' THEN 1 ELSE 0 END) as count_3,
            SUM(CASE WHEN g.grade = '2' THEN 1 ELSE 0 END) as count_2,
            SUM(CASE WHEN g.grade = 'Н' THEN 1 ELSE 0 END) as count_n
        FROM groups gr
        LEFT JOIN students s ON s.group_id = gr.id
        LEFT JOIN grades g ON g.student_id = s.id
        GROUP BY gr.id
        ORDER BY avg_grade DESC
    """).fetchall()

    # Топ-5 лучших студентов потока
    top_students = conn.execute("""
        SELECT 
            s.full_name,
            gr.name as group_name,
            ROUND(AVG(CASE WHEN g.grade IN ('2','3','4','5') THEN CAST(g.grade AS INTEGER) END), 2) as avg_grade,
            COUNT(g.id) as exams_passed
        FROM students s
        JOIN groups gr ON s.group_id = gr.id
        JOIN grades g ON g.student_id = s.id
        WHERE g.grade IN ('2','3','4','5')
        GROUP BY s.id
        ORDER BY avg_grade DESC, exams_passed DESC
        LIMIT 5
    """).fetchall()

    conn.close()
    return render_template(
        "index.html",
        groups=groups,
        selected_group=selected_group,
        exams=exams,
        students=students,
        grades_map=grades_map,
        today_str=today_str,
        active_tab=active_tab,
        student_stats=student_stats,
        group_stats=group_stats,
        top_students=top_students
    )


@app.route("/set_grade", methods=["POST"])
def set_grade():
    student_id = request.form.get("student_id", type=int)
    exam_id = request.form.get("exam_id", type=int)
    grade = request.form.get("grade")
    group_id = request.form.get("group_id", type=int)
    conn = get_db()
    today_str = date.today().isoformat()

    exam = conn.execute("""
        SELECT e.exam_date
        FROM exams e
        JOIN students s ON s.group_id = e.group_id
        WHERE e.id = ? AND s.id = ?
    """, (exam_id, student_id)).fetchone()

    if grade not in ('2', '3', '4', '5', 'Н'):
        flash("Указана недопустимая оценка.", "error")
    elif not exam:
        flash("Студент и экзамен должны относиться к одной группе.", "error")
    elif exam["exam_date"] != today_str:
        flash("Оценки можно редактировать только в день проведения экзамена.", "error")
    else:
        conn.execute("""
            INSERT INTO grades (student_id, exam_id, grade, created_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(student_id, exam_id) DO UPDATE SET grade = excluded.grade
        """, (student_id, exam_id, grade, today_str))
        conn.commit()
        flash("Оценка успешно зафиксирована!", "success")

    conn.close()
    return redirect(url_for("index", group_id=group_id, tab="journal"))


@app.route("/add_exam", methods=["POST"])
def add_exam():
    subject = request.form.get("subject", "").strip()
    exam_date = request.form.get("exam_date", "")
    group_id = request.form.get("group_id", type=int)

    if subject and exam_date and group_id:
        conn = get_db()
        conn.execute(
            "INSERT INTO exams (subject, exam_date, group_id) VALUES (?, ?, ?)",
            (subject, exam_date, group_id)
        )
        conn.commit()
        conn.close()
        flash(f"Экзамен «{subject}» добавлен в расписание!", "success")

    return redirect(url_for("index", group_id=group_id, tab="journal"))


@app.route("/group_journal/<int:group_id>")
def group_journal(group_id):
    """Сохраняет прежнюю ссылку на журнал группы."""
    return redirect(url_for("index", group_id=group_id, tab="journal"))


@app.route("/add_student", methods=["POST"])
def add_student():
    """Добавление нового студента в группу"""
    full_name = request.form.get("full_name", "").strip()
    group_id = request.form.get("group_id", type=int)
    
    if full_name and group_id:
        conn = get_db()
        conn.execute(
            "INSERT INTO students (full_name, group_id) VALUES (?, ?)",
            (full_name, group_id)
        )
        conn.commit()
        conn.close()
        flash(f"Студент {full_name} добавлен в группу!", "success")
    
    return redirect(url_for("index", group_id=group_id, tab="journal"))


if __name__ == "__main__":
    init_db()
    app.run(debug=True)
