-- Let staff access their own issued salary records without granting payroll management.
INSERT INTO `permission` (`id`,`code`,`name`,`module`,`description`,`is_configurable`)
VALUES (UUID(),'VIEW_OWN_SALARY_INVOICES','View own salary invoices','Payroll',
        'View salary invoices for the signed-in staff member only.',0)
ON DUPLICATE KEY UPDATE `name`=VALUES(`name`),`module`=VALUES(`module`),
                        `description`=VALUES(`description`),`is_configurable`=VALUES(`is_configurable`);

INSERT INTO `role_permission` (`id`,`role_id`,`permission_id`,`granted`)
SELECT UUID(),r.id,p.id,1
FROM `role` r JOIN `permission` p ON p.code='VIEW_OWN_SALARY_INVOICES'
WHERE r.name='STAFF'
ON DUPLICATE KEY UPDATE `granted`=1;
