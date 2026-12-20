-- =============================================================================
-- 003_seed_dev.sql — Synthetic Employee & Leave Seed Data
-- Note: Passwords are NOT committed here; scripts/seed.py creates bcrypt hashes.
-- Matches hr-it-helpdesk-architecture.md §14 (E102 has 24 - 10 = 14 remaining).
-- =============================================================================

INSERT INTO departments (department_id, name, description, head_role_title, helpdesk_channel) VALUES
    ('ENG', 'Engineering', 'Product engineering, platform infrastructure, and QA teams.', 'VP of Engineering', '#eng-help'),
    ('HR', 'Human Resources', 'People operations, leave management, benefits, and workplace policies.', 'Head of People Operations', '#hr-helpdesk'),
    ('IT', 'IT', 'Internal IT support, laptops, networking, VPN, security, and access management.', 'Director of IT', '#it-helpdesk')
ON CONFLICT (department_id) DO NOTHING;

INSERT INTO employees (employee_id, name, work_email, designation, department_id, manager_id, work_location, joining_date, role, active) VALUES
    ('E102', 'Priya Nair', 'priya.nair@acme-corp.test', 'HR Executive', 'HR', NULL, 'Bengaluru', '2022-04-18', 'hr_admin', TRUE),
    ('E101', 'Rahul Verma', 'rahul.verma@acme-corp.test', 'Software Engineer', 'ENG', NULL, 'Hyderabad', '2023-07-03', 'employee', TRUE),
    ('E103', 'Arjun Rao', 'arjun.rao@acme-corp.test', 'IT Analyst', 'IT', NULL, 'Hyderabad', '2021-11-15', 'it_admin', TRUE)
ON CONFLICT (employee_id) DO NOTHING;

-- Set reporting lines cleanly after root employees exist
UPDATE employees SET manager_id = 'E102' WHERE employee_id = 'E101' AND manager_id IS NULL;

INSERT INTO leave_types (leave_type, description, carry_forward_allowed, carry_forward_max) VALUES
    ('annual', 'Paid annual vacation leave accrued yearly.', TRUE, 5),
    ('sick', 'Paid sick and medical recovery leave.', FALSE, 0),
    ('casual', 'Short-notice personal or casual leave.', FALSE, 0)
ON CONFLICT (leave_type) DO NOTHING;

INSERT INTO leave_balances (employee_id, leave_type, year, entitled, used, carried_forward) VALUES
    ('E101', 'annual', 2026, 24, 8, 0),
    ('E101', 'sick',   2026, 12, 2, 0),
    ('E101', 'casual', 2026, 6,  1, 0),
    ('E102', 'annual', 2026, 24, 10, 0),
    ('E102', 'sick',   2026, 12, 1, 0),
    ('E102', 'casual', 2026, 6,  2, 0),
    ('E103', 'annual', 2026, 24, 15, 2),
    ('E103', 'sick',   2026, 12, 0, 0),
    ('E103', 'casual', 2026, 6,  3, 0)
ON CONFLICT (employee_id, leave_type, year) DO NOTHING;

INSERT INTO leave_requests (employee_id, leave_type, start_date, end_date, days, reason, status)
SELECT v.employee_id, v.leave_type, v.start_date::date, v.end_date::date, v.days, v.reason, v.status
FROM (VALUES
    ('E102', 'annual', '2026-03-02', '2026-03-06', 5.0, 'Family vacation', 'approved'),
    ('E102', 'annual', '2026-07-13', '2026-07-17', 5.0, 'Personal travel', 'approved'),
    ('E102', 'sick',   '2026-04-21', '2026-04-21', 1.0, 'Medical appointment', 'approved'),
    ('E102', 'annual', '2026-12-28', '2026-12-30', 3.0, 'Year-end break', 'pending'),
    ('E101', 'annual', '2026-02-09', '2026-02-13', 5.0, 'Home visit', 'approved'),
    ('E101', 'annual', '2026-06-03', '2026-06-05', 3.0, 'Personal leave', 'approved'),
    ('E101', 'sick',   '2026-05-11', '2026-05-11', 1.0, 'Fever', 'approved'),
    ('E103', 'annual', '2026-01-19', '2026-01-23', 5.0, 'Family function', 'approved'),
    ('E103', 'annual', '2026-08-10', '2026-08-21', 10.0, 'International trip', 'approved')
) AS v(employee_id, leave_type, start_date, end_date, days, reason, status)
WHERE NOT EXISTS (
    SELECT 1 FROM leave_requests lr
    WHERE lr.employee_id = v.employee_id AND lr.start_date = v.start_date::date AND lr.leave_type = v.leave_type
);
