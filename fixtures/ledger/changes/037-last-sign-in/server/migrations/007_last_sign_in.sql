-- NULL for somebody who has never signed in
ALTER TABLE users ADD COLUMN last_sign_in_at TEXT;

UPDATE users SET last_sign_in_at = (
    SELECT MAX(at) FROM activity
    WHERE subject_type = 'user' AND subject_id = users.id AND action = 'user.signed_in'
);
