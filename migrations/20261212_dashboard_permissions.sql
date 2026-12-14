-- Adds user-specific dashboard customization and dashboard record permissions.
-- Existing grants can be assigned from Manager > Permission Settings.
CREATE TABLE IF NOT EXISTS `user_dashboard_layout` (
  `user_id` CHAR(36) PRIMARY KEY,
  `layout_json` JSON NOT NULL,
  `updated_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  CONSTRAINT `fk_dashboard_layout_user` FOREIGN KEY (`user_id`) REFERENCES `user`(`id`) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

INSERT INTO `permission` (`id`,`code`,`name`,`module`,`description`,`is_configurable`)
VALUES
  (UUID(),'CUSTOMIZE_DASHBOARD','Customize dashboard layout','Dashboard','Reorder and hide dashboard cards for your account.',0),
  (UUID(),'EDIT_DASHBOARD_RECORDS','Edit dashboard records','Dashboard','Edit the records shown on your dashboard within your account data scope.',0)
ON DUPLICATE KEY UPDATE `name`=VALUES(`name`), `module`=VALUES(`module`), `description`=VALUES(`description`), `is_configurable`=VALUES(`is_configurable`);

-- Existing Owners retain access to the new controls. Managers and other roles
-- receive these permissions only when an Owner grants them per user.
INSERT INTO `role_permission` (`id`,`role_id`,`permission_id`,`granted`)
SELECT UUID(), r.id, p.id, 1
FROM `role` r JOIN `permission` p
  ON p.code IN ('CUSTOMIZE_DASHBOARD','EDIT_DASHBOARD_RECORDS')
WHERE r.name='OWNER'
ON DUPLICATE KEY UPDATE `granted`=1;
