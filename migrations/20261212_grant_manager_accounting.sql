-- Restore the Accounting permission for the Manager role.
-- Individual user-level denials remain in place and continue to be respected.
INSERT INTO `role_permission` (`id`,`role_id`,`permission_id`,`granted`)
SELECT UUID(), r.id, p.id, 1
FROM `role` r
JOIN `permission` p ON p.code='ACCOUNTING'
WHERE r.name='MANAGER'
ON DUPLICATE KEY UPDATE `granted`=1;
