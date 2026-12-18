-- Additive CCTV inventory schema. Apply once to an existing ComplexMS database.
-- Connection values are ciphertext only; CCTV_ENCRYPTION_KEY stays outside MySQL.
CREATE TABLE `cctv_camera_group` (
  `id` CHAR(36) PRIMARY KEY,
  `name` VARCHAR(255) NOT NULL,
  `floor` VARCHAR(50) NOT NULL,
  `description` TEXT,
  `created_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  `updated_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  INDEX `idx_cctv_group_floor` (`floor`),
  UNIQUE KEY `uq_cctv_group_name_floor` (`name`,`floor`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE `cctv_recorder` (
  `id` CHAR(36) PRIMARY KEY,
  `name` VARCHAR(255) NOT NULL,
  `device_type` ENUM('NVR','DVR') NOT NULL,
  `manufacturer` VARCHAR(255),
  `model` VARCHAR(255),
  `serial_number` VARCHAR(255),
  `floor` VARCHAR(50) NOT NULL,
  `channel_count` SMALLINT UNSIGNED,
  `management_address_ciphertext` BLOB,
  `connection_username_ciphertext` BLOB,
  `connection_password_ciphertext` BLOB,
  `notes` TEXT,
  `created_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  `updated_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  INDEX `idx_cctv_recorder_floor` (`floor`),
  INDEX `idx_cctv_recorder_type` (`device_type`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE `cctv_camera` (
  `id` CHAR(36) PRIMARY KEY,
  `name` VARCHAR(255) NOT NULL,
  `floor` VARCHAR(50) NOT NULL,
  `location` VARCHAR(255),
  `group_id` CHAR(36),
  `recorder_id` CHAR(36),
  `channel_number` VARCHAR(20),
  `manufacturer` VARCHAR(255),
  `model` VARCHAR(255),
  `connection_url_ciphertext` BLOB,
  `connection_username_ciphertext` BLOB,
  `connection_password_ciphertext` BLOB,
  `notes` TEXT,
  `created_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  `updated_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  INDEX `idx_cctv_camera_floor` (`floor`),
  INDEX `idx_cctv_camera_group` (`group_id`),
  INDEX `idx_cctv_camera_recorder` (`recorder_id`),
  CONSTRAINT `fk_cctv_camera_group` FOREIGN KEY (`group_id`) REFERENCES `cctv_camera_group`(`id`) ON DELETE SET NULL,
  CONSTRAINT `fk_cctv_camera_recorder` FOREIGN KEY (`recorder_id`) REFERENCES `cctv_recorder`(`id`) ON DELETE SET NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
