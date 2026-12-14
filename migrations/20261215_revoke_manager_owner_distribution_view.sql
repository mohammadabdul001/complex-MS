-- Manager role should not see owner distribution totals by default.
UPDATE `role_permission` rp
JOIN `role` r ON r.id=rp.role_id
JOIN `permission` p ON p.id=rp.permission_id
SET rp.granted=0
WHERE r.name='MANAGER' AND p.code='VIEW_OWNER_DISTRIBUTIONS';
