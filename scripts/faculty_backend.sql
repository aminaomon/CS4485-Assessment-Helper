\pset pager off
\pset null '(unknown)'
\timing on
BEGIN READ ONLY;
SHOW transaction_read_only;

\echo '1. Explicit demo account -> role -> Faculty mapping'
SELECT u.username,
       string_agg(DISTINCT g.name, ', ' ORDER BY g.name) AS roles,
       l.faculty_id, f.display_name
FROM auth_user u
LEFT JOIN auth_user_groups ug ON ug.user_id = u.id
LEFT JOIN auth_group g ON g.id = ug.group_id
LEFT JOIN faculty_account_link l ON l.account_id = u.id
LEFT JOIN faculty f ON f.id = l.faculty_id
WHERE u.username IN ('demo.faculty', 'demo.faculty2', 'demo.unlinked', 'demo.committee')
GROUP BY u.username, l.faculty_id, f.display_name
ORDER BY u.username;

\echo '2. Faculty teaching history joined to courses, semesters and meetings'
SELECT u.username, f.display_name, sem.code AS semester,
       c.subject_prefix || ' ' || c.course_number AS course,
       s.number AS section, m.weekday, m.start_time, m.end_time, m.timezone
FROM auth_user u
JOIN faculty_account_link l ON l.account_id = u.id
JOIN faculty f ON f.id = l.faculty_id
JOIN teaching_assignment t ON t.faculty_id = f.id
JOIN section s ON s.section_id = t.section_id
JOIN semester sem ON sem.semester_id = s.semester_id
JOIN course c ON c.course_id = s.course_id
LEFT JOIN section_meeting m ON m.section_id = s.section_id
WHERE u.username IN ('demo.faculty', 'demo.faculty2')
ORDER BY u.username, sem.starts_on DESC, c.subject_prefix, c.course_number, s.number, m.weekday;

\echo '3. One section shared by two teaching assignments'
SELECT sem.code, c.subject_prefix || ' ' || c.course_number AS course,
       s.number AS section, count(DISTINCT t.faculty_id) AS instructors,
       string_agg(DISTINCT f.display_name, ', ' ORDER BY f.display_name) AS faculty
FROM teaching_assignment t
JOIN faculty f ON f.id = t.faculty_id
JOIN faculty_account_link l ON l.faculty_id = f.id
JOIN auth_user u ON u.id = l.account_id
JOIN section s ON s.section_id = t.section_id
JOIN course c ON c.course_id = s.course_id
JOIN semester sem ON sem.semester_id = s.semester_id
WHERE u.username IN ('demo.faculty', 'demo.faculty2')
GROUP BY s.section_id, sem.code, c.subject_prefix, c.course_number, s.number
HAVING count(DISTINCT t.faculty_id) > 1;

\echo '4. Saved current cycles using the Chicago calendar date'
WITH current_cycles AS (
    SELECT e.cycle_id, e.faculty_id, e.status, e.due_date, s.code, s.signup_deadline
    FROM evaluation_cycle e
    JOIN semester s ON s.semester_id = e.semester_id
    WHERE (CURRENT_TIMESTAMP AT TIME ZONE 'America/Chicago')::date
          BETWEEN s.starts_on AND s.ends_on
)
SELECT u.username, f.display_name, c.code AS semester, c.status, c.due_date,
       c.signup_deadline,
       count(c.cycle_id) OVER (PARTITION BY u.id) AS matching_current_cycles
FROM auth_user u
JOIN faculty_account_link l ON l.account_id = u.id
JOIN faculty f ON f.id = l.faculty_id
LEFT JOIN current_cycles c ON c.faculty_id = f.id
WHERE u.username IN ('demo.faculty', 'demo.faculty2')
ORDER BY u.username;

\echo '5. Stored uniqueness, foreign-key and interval constraints'
SELECT r.relname AS table_name, c.conname,
       pg_get_constraintdef(c.oid, true) AS definition
FROM pg_constraint c
JOIN pg_class r ON r.oid = c.conrelid
JOIN pg_namespace n ON n.oid = r.relnamespace
WHERE n.nspname = 'public'
  AND (
      c.conname IN (
          'section_unique_offering', 'teaching_unique_faculty_section',
          'cycle_unique_faculty_semester', 'meeting_times_in_order',
          'meeting_dates_in_order', 'semester_dates_in_order',
          'course_source_pair_complete', 'course_unique_source'
      )
      OR (r.relname IN ('faculty_account_link', 'teaching_assignment')
          AND c.contype IN ('p', 'f', 'u'))
  )
ORDER BY r.relname, c.conname;

ROLLBACK;
\echo 'SQL demo complete. Read-only transaction rolled back.'
