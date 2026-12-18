-- ComplexMS MySQL Schema (MySQL 8+)
-- Single Manager enforced via generated column + unique index.

DROP DATABASE IF EXISTS complexos;
CREATE DATABASE complexos CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci;
USE complexos;

CREATE TABLE `role` (
  `id` CHAR(36) PRIMARY KEY,
  `name` VARCHAR(50) NOT NULL UNIQUE,
  `is_system` TINYINT(1) NOT NULL DEFAULT 1,
  `description` VARCHAR(255),
  `created_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE `permission` (
  `id` CHAR(36) PRIMARY KEY,
  `code` VARCHAR(100) NOT NULL UNIQUE,
  `name` VARCHAR(100) NOT NULL,
  `module` VARCHAR(100) NOT NULL,
  `description` TEXT,
  `is_configurable` TINYINT(1) NOT NULL DEFAULT 0,
  `created_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  INDEX `idx_permission_module` (`module`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE `user` (
  `id` CHAR(36) PRIMARY KEY,
  `email` VARCHAR(255) NOT NULL UNIQUE,
  `phone` VARCHAR(50),
  `password_hash` VARCHAR(255) NOT NULL,
  `full_name` VARCHAR(255) NOT NULL,
  `role` ENUM('MANAGER','OWNER','TENANT','STAFF') NOT NULL DEFAULT 'TENANT',
  `status` ENUM('PENDING','ACTIVE','SUSPENDED','REJECTED') NOT NULL DEFAULT 'PENDING',
  `profile_image` VARCHAR(500),
  `email_verified` TINYINT(1) NOT NULL DEFAULT 0,
  `email_verification_token` VARCHAR(255),
  `email_verification_expires` DATETIME,
  `password_reset_token` VARCHAR(255),
  `password_reset_expires` DATETIME,
  `failed_login_attempts` INT NOT NULL DEFAULT 0,
  `lock_until` DATETIME,
  `last_login_at` DATETIME,
  `created_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  `updated_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  `deleted_at` DATETIME,
  -- Generated flag: 1 only for MANAGER, NULL otherwise -> unique index enforces single manager
  `manager_flag` TINYINT GENERATED ALWAYS AS (CASE WHEN `role` = 'MANAGER' THEN 1 ELSE NULL END) VIRTUAL,
  INDEX `idx_user_email` (`email`),
  INDEX `idx_user_role_status` (`role`, `status`),
  INDEX `idx_user_deleted` (`deleted_at`),
  UNIQUE KEY `unique_manager` (`manager_flag`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE `role_permission` (
  `id` CHAR(36) PRIMARY KEY,
  `role_id` CHAR(36) NOT NULL,
  `permission_id` CHAR(36) NOT NULL,
  `granted` TINYINT(1) NOT NULL DEFAULT 1,
  `created_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  UNIQUE KEY `uq_rp` (`role_id`, `permission_id`),
  INDEX `idx_rp_role` (`role_id`),
  INDEX `idx_rp_perm` (`permission_id`),
  FOREIGN KEY (`role_id`) REFERENCES `role`(`id`) ON DELETE CASCADE,
  FOREIGN KEY (`permission_id`) REFERENCES `permission`(`id`) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE `user_permission_override` (
  `id` CHAR(36) PRIMARY KEY,
  `user_id` CHAR(36) NOT NULL,
  `permission_id` CHAR(36) NOT NULL,
  `granted` TINYINT(1) NOT NULL DEFAULT 0,
  `created_by` CHAR(36),
  `created_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  `updated_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  UNIQUE KEY `uq_upo` (`user_id`, `permission_id`),
  INDEX `idx_upo_user` (`user_id`),
  FOREIGN KEY (`user_id`) REFERENCES `user`(`id`) ON DELETE CASCADE,
  FOREIGN KEY (`permission_id`) REFERENCES `permission`(`id`) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE `user_dashboard_layout` (
  `user_id` CHAR(36) PRIMARY KEY,
  `layout_json` JSON NOT NULL,
  `updated_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  CONSTRAINT `fk_dashboard_layout_user` FOREIGN KEY (`user_id`) REFERENCES `user`(`id`) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE `shop` (
  `id` CHAR(36) PRIMARY KEY,
  `shop_number` VARCHAR(50) NOT NULL UNIQUE,
  `name` VARCHAR(255) NOT NULL,
  `floor` VARCHAR(50) NOT NULL,
  `wing` VARCHAR(50),
  `area_sq_ft` DECIMAL(10,2) NOT NULL,
  `shop_type` VARCHAR(100) NOT NULL,
  `monthly_rent` DECIMAL(12,2) NOT NULL,
  `security_deposit` DECIMAL(12,2) NOT NULL,
  `status` ENUM('AVAILABLE','OCCUPIED','RESERVED','UNDER_MAINTENANCE') NOT NULL DEFAULT 'AVAILABLE',
  `description` TEXT,
  `images` JSON,
  `documents` JSON,
  `created_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  `updated_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  `deleted_at` DATETIME,
  INDEX `idx_shop_number` (`shop_number`),
  INDEX `idx_shop_status` (`status`),
  INDEX `idx_shop_floor` (`floor`),
  INDEX `idx_shop_deleted` (`deleted_at`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE `shop_owner` (
  `id` CHAR(36) PRIMARY KEY,
  `shop_id` CHAR(36) NOT NULL,
  `owner_id` CHAR(36) NOT NULL,
  `ownership_percentage` DECIMAL(5,2) NOT NULL,
  `is_primary` TINYINT(1) NOT NULL DEFAULT 0,
  `created_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  UNIQUE KEY `uq_so` (`shop_id`, `owner_id`),
  INDEX `idx_so_shop` (`shop_id`),
  INDEX `idx_so_owner` (`owner_id`),
  FOREIGN KEY (`shop_id`) REFERENCES `shop`(`id`) ON DELETE CASCADE,
  FOREIGN KEY (`owner_id`) REFERENCES `user`(`id`) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE `shop_tenant` (
  `id` CHAR(36) PRIMARY KEY,
  `shop_id` CHAR(36) NOT NULL,
  `tenant_id` CHAR(36) NOT NULL,
  `lease_id` CHAR(36),
  `occupied_from` DATETIME,
  `occupied_to` DATETIME,
  `is_active` TINYINT(1) NOT NULL DEFAULT 1,
  `created_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  UNIQUE KEY `uq_st` (`shop_id`, `tenant_id`),
  INDEX `idx_st_shop` (`shop_id`),
  INDEX `idx_st_tenant` (`tenant_id`),
  INDEX `idx_st_active` (`is_active`),
  FOREIGN KEY (`shop_id`) REFERENCES `shop`(`id`) ON DELETE CASCADE,
  FOREIGN KEY (`tenant_id`) REFERENCES `user`(`id`) ON DELETE CASCADE,
  FOREIGN KEY (`lease_id`) REFERENCES `lease_agreement`(`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE `expense_category` (
  `id` CHAR(36) PRIMARY KEY,
  `name` VARCHAR(100) NOT NULL,
  `code` VARCHAR(50) NOT NULL UNIQUE,
  `description` TEXT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE `lease_agreement` (
  `id` CHAR(36) PRIMARY KEY,
  `agreement_number` VARCHAR(100) NOT NULL UNIQUE,
  `shop_id` CHAR(36) NOT NULL,
  `owner_id` CHAR(36) NOT NULL,
  `tenant_id` CHAR(36) NOT NULL,
  `start_date` DATETIME NOT NULL,
  `end_date` DATETIME NOT NULL,
  `monthly_rent` DECIMAL(12,2) NOT NULL,
  `deposit` DECIMAL(12,2) NOT NULL,
  `payment_terms` VARCHAR(255),
  `renewal_conditions` VARCHAR(255),
  `document` VARCHAR(500),
  `status` ENUM('DRAFT','ACTIVE','EXPIRING','EXPIRED','TERMINATED') NOT NULL DEFAULT 'DRAFT',
  `created_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  `updated_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  INDEX `idx_lease_number` (`agreement_number`),
  INDEX `idx_lease_shop` (`shop_id`),
  INDEX `idx_lease_tenant` (`tenant_id`),
  INDEX `idx_lease_owner` (`owner_id`),
  INDEX `idx_lease_status` (`status`),
  FOREIGN KEY (`shop_id`) REFERENCES `shop`(`id`) ON DELETE CASCADE,
  FOREIGN KEY (`owner_id`) REFERENCES `user`(`id`),
  FOREIGN KEY (`tenant_id`) REFERENCES `user`(`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE `staff` (
  `id` CHAR(36) PRIMARY KEY,
  `user_id` CHAR(36) NOT NULL UNIQUE,
  `employee_number` VARCHAR(50) NOT NULL UNIQUE,
  `designation` VARCHAR(100),
  `department` VARCHAR(100),
  `base_salary` DECIMAL(12,2),
  `hire_date` DATETIME,
  `employment_type` ENUM('FULL_TIME','PART_TIME','CONTRACT') NOT NULL DEFAULT 'FULL_TIME',
  `is_active` TINYINT(1) NOT NULL DEFAULT 1,
  `created_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  `updated_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  INDEX `idx_staff_enum` (`employee_number`),
  INDEX `idx_staff_user` (`user_id`),
  INDEX `idx_staff_active` (`is_active`),
  FOREIGN KEY (`user_id`) REFERENCES `user`(`id`) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE `employee` (
  `id` CHAR(36) PRIMARY KEY,
  `staff_id` CHAR(36) NOT NULL UNIQUE,
  `job_title` VARCHAR(100),
  `pay_grade` VARCHAR(50),
  `tax_info` VARCHAR(255),
  `bank_account` VARCHAR(255),
  `created_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  `updated_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  INDEX `idx_emp_staff` (`staff_id`),
  FOREIGN KEY (`staff_id`) REFERENCES `staff`(`id`) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE `rent_invoice` (
  `id` CHAR(36) PRIMARY KEY,
  `invoice_number` VARCHAR(100) NOT NULL UNIQUE,
  `lease_id` CHAR(36) NOT NULL,
  `shop_id` CHAR(36) NOT NULL,
  `tenant_id` CHAR(36) NOT NULL,
  `owner_id` CHAR(36) NOT NULL,
  `amount` DECIMAL(12,2) NOT NULL,
  `due_date` DATETIME NOT NULL,
  `period_start` DATETIME NOT NULL,
  `period_end` DATETIME NOT NULL,
  `late_fee` DECIMAL(12,2) NOT NULL DEFAULT 0,
  `status` ENUM('DRAFT','SENT','PAID','PARTIAL','OVERDUE','VOIDED') NOT NULL DEFAULT 'SENT',
  `pdf_url` VARCHAR(500),
  `created_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  `updated_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  INDEX `idx_invoice_number` (`invoice_number`),
  INDEX `idx_invoice_shop` (`shop_id`),
  INDEX `idx_invoice_tenant` (`tenant_id`),
  INDEX `idx_invoice_owner` (`owner_id`),
  INDEX `idx_invoice_status` (`status`),
  INDEX `idx_invoice_due` (`due_date`),
  FOREIGN KEY (`lease_id`) REFERENCES `lease_agreement`(`id`) ON DELETE CASCADE,
  FOREIGN KEY (`shop_id`) REFERENCES `shop`(`id`) ON DELETE CASCADE,
  FOREIGN KEY (`tenant_id`) REFERENCES `user`(`id`),
  FOREIGN KEY (`owner_id`) REFERENCES `user`(`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE `payment` (
  `id` CHAR(36) PRIMARY KEY,
  `payment_number` VARCHAR(100) NOT NULL UNIQUE,
  `invoice_id` CHAR(36),
  `tenant_id` CHAR(36) NOT NULL,
  `amount` DECIMAL(12,2) NOT NULL,
  `payment_date` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  `method` VARCHAR(50),
  `reference` VARCHAR(255),
  `receipt_url` VARCHAR(500),
  `status` ENUM('PENDING','COMPLETED','FAILED','REFUNDED') NOT NULL DEFAULT 'COMPLETED',
  `reconciled_at` DATETIME,
  `reconciled_by` CHAR(36),
  `statement_reference` VARCHAR(255),
  `created_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  INDEX `idx_payment_number` (`payment_number`),
  INDEX `idx_payment_tenant` (`tenant_id`),
  INDEX `idx_payment_invoice` (`invoice_id`),
  INDEX `idx_payment_date` (`payment_date`),
  INDEX `idx_payment_status` (`status`),
  FOREIGN KEY (`invoice_id`) REFERENCES `rent_invoice`(`id`) ON DELETE SET NULL,
  FOREIGN KEY (`tenant_id`) REFERENCES `user`(`id`),
  FOREIGN KEY (`reconciled_by`) REFERENCES `user`(`id`) ON DELETE SET NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE `payment_allocation` (
  `id` CHAR(36) PRIMARY KEY,
  `payment_id` CHAR(36) NOT NULL,
  `invoice_id` CHAR(36) NOT NULL,
  `amount` DECIMAL(12,2) NOT NULL,
  `created_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  UNIQUE KEY `uq_pa` (`payment_id`, `invoice_id`),
  INDEX `idx_pa_payment` (`payment_id`),
  INDEX `idx_pa_invoice` (`invoice_id`),
  FOREIGN KEY (`payment_id`) REFERENCES `payment`(`id`) ON DELETE CASCADE,
  FOREIGN KEY (`invoice_id`) REFERENCES `rent_invoice`(`id`) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE `expense` (
  `id` CHAR(36) PRIMARY KEY,
  `expense_number` VARCHAR(100) NOT NULL UNIQUE,
  `category_id` CHAR(36) NOT NULL,
  `shop_id` CHAR(36) NOT NULL,
  `amount` DECIMAL(12,2) NOT NULL,
  `date` DATETIME NOT NULL,
  `description` VARCHAR(1000),
  `vendor` VARCHAR(255),
  `receipt_url` VARCHAR(500),
  `status` ENUM('PENDING','APPROVED','REJECTED','PAID') NOT NULL DEFAULT 'PENDING',
  `approved_by_id` CHAR(36),
  `approved_at` DATETIME,
  `paid_at` DATETIME,
  `created_by` CHAR(36) NOT NULL,
  `created_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  `updated_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  INDEX `idx_expense_number` (`expense_number`),
  INDEX `idx_expense_shop` (`shop_id`),
  INDEX `idx_expense_status` (`status`),
  INDEX `idx_expense_date` (`date`),
  INDEX `idx_expense_category` (`category_id`),
  FOREIGN KEY (`category_id`) REFERENCES `expense_category`(`id`),
  FOREIGN KEY (`shop_id`) REFERENCES `shop`(`id`) ON DELETE CASCADE,
  FOREIGN KEY (`approved_by_id`) REFERENCES `user`(`id`) ON DELETE SET NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE `expense_approval` (
  `id` CHAR(36) PRIMARY KEY,
  `expense_id` CHAR(36) NOT NULL,
  `approver_id` CHAR(36) NOT NULL,
  `status` ENUM('PENDING','APPROVED','REJECTED') NOT NULL DEFAULT 'PENDING',
  `comment` TEXT,
  `created_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  INDEX `idx_ea_expense` (`expense_id`),
  INDEX `idx_ea_approver` (`approver_id`),
  INDEX `idx_ea_status` (`status`),
  FOREIGN KEY (`expense_id`) REFERENCES `expense`(`id`) ON DELETE CASCADE,
  FOREIGN KEY (`approver_id`) REFERENCES `user`(`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE `attendance` (
  `id` CHAR(36) PRIMARY KEY,
  `staff_id` CHAR(36) NOT NULL,
  `date` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  `status` ENUM('PRESENT','ABSENT','LEAVE','HALF_DAY') NOT NULL DEFAULT 'PRESENT',
  `check_in` DATETIME,
  `check_out` DATETIME,
  `working_hours` DECIMAL(5,2),
  `notes` TEXT,
  `created_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  UNIQUE KEY `uq_att` (`staff_id`, `date`),
  INDEX `idx_att_staff` (`staff_id`),
  INDEX `idx_att_date` (`date`),
  INDEX `idx_att_status` (`status`),
  FOREIGN KEY (`staff_id`) REFERENCES `staff`(`id`) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE `payroll` (
  `id` CHAR(36) PRIMARY KEY,
  `payroll_number` VARCHAR(100) NOT NULL UNIQUE,
  `period_start` DATETIME NOT NULL,
  `period_end` DATETIME NOT NULL,
  `status` VARCHAR(50) NOT NULL DEFAULT 'DRAFT',
  `total_gross` DECIMAL(14,2) NOT NULL DEFAULT 0,
  `total_deductions` DECIMAL(14,2) NOT NULL DEFAULT 0,
  `total_net` DECIMAL(14,2) NOT NULL DEFAULT 0,
  `paid_at` DATETIME,
  `created_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  `updated_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  INDEX `idx_payroll_number` (`payroll_number`),
  INDEX `idx_payroll_period` (`period_start`),
  INDEX `idx_payroll_status` (`status`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE `payroll_item` (
  `id` CHAR(36) PRIMARY KEY,
  `payroll_id` CHAR(36) NOT NULL,
  `staff_id` CHAR(36) NOT NULL,
  `gross` DECIMAL(12,2) NOT NULL DEFAULT 0,
  `allowances` DECIMAL(12,2) NOT NULL DEFAULT 0,
  `deductions` DECIMAL(12,2) NOT NULL DEFAULT 0,
  `bonus` DECIMAL(12,2) NOT NULL DEFAULT 0,
  `net` DECIMAL(12,2) NOT NULL DEFAULT 0,
  `payment_status` VARCHAR(50) NOT NULL DEFAULT 'PENDING',
  `paid_at` DATETIME,
  INDEX `idx_pi_payroll` (`payroll_id`),
  INDEX `idx_pi_staff` (`staff_id`),
  INDEX `idx_pi_status` (`payment_status`),
  FOREIGN KEY (`payroll_id`) REFERENCES `payroll`(`id`) ON DELETE CASCADE,
  FOREIGN KEY (`staff_id`) REFERENCES `staff`(`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE `maintenance_ticket` (
  `id` CHAR(36) PRIMARY KEY,
  `ticket_number` VARCHAR(100) NOT NULL UNIQUE,
  `shop_id` CHAR(36),
  `location` VARCHAR(255),
  `requester_id` CHAR(36) NOT NULL,
  `assignee_id` CHAR(36),
  `category` VARCHAR(100),
  `description` VARCHAR(1000),
  `images` JSON,
  `priority` ENUM('LOW','MEDIUM','HIGH','URGENT') NOT NULL DEFAULT 'MEDIUM',
  `status` ENUM('OPEN','ASSIGNED','IN_PROGRESS','ON_HOLD','COMPLETED','CANCELLED') NOT NULL DEFAULT 'OPEN',
  `due_date` DATETIME,
  `resolution_notes` TEXT,
  `completed_at` DATETIME,
  `created_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  `updated_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  INDEX `idx_ticket_number` (`ticket_number`),
  INDEX `idx_ticket_shop` (`shop_id`),
  INDEX `idx_ticket_requester` (`requester_id`),
  INDEX `idx_ticket_assignee` (`assignee_id`),
  INDEX `idx_ticket_status` (`status`),
  INDEX `idx_ticket_priority` (`priority`),
  FOREIGN KEY (`shop_id`) REFERENCES `shop`(`id`) ON DELETE CASCADE,
  FOREIGN KEY (`requester_id`) REFERENCES `user`(`id`),
  FOREIGN KEY (`assignee_id`) REFERENCES `staff`(`id`) ON DELETE SET NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE `maintenance_attachment` (
  `id` CHAR(36) PRIMARY KEY,
  `ticket_id` CHAR(36) NOT NULL,
  `file_url` VARCHAR(500) NOT NULL,
  `file_name` VARCHAR(255) NOT NULL,
  `uploaded_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  INDEX `idx_ma_ticket` (`ticket_id`),
  FOREIGN KEY (`ticket_id`) REFERENCES `maintenance_ticket`(`id`) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE `maintenance_status_history` (
  `id` CHAR(36) PRIMARY KEY,
  `ticket_id` CHAR(36) NOT NULL,
  `changed_by` CHAR(36),
  `from_status` VARCHAR(50),
  `to_status` VARCHAR(50) NOT NULL,
  `note` VARCHAR(1000),
  `created_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  INDEX `idx_msh_ticket_date` (`ticket_id`,`created_at`),
  FOREIGN KEY (`ticket_id`) REFERENCES `maintenance_ticket`(`id`) ON DELETE CASCADE,
  FOREIGN KEY (`changed_by`) REFERENCES `user`(`id`) ON DELETE SET NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE `accounting_account` (
  `id` CHAR(36) PRIMARY KEY,
  `account_code` VARCHAR(50) NOT NULL UNIQUE,
  `name` VARCHAR(200) NOT NULL,
  `type` ENUM('ASSET','LIABILITY','EQUITY','INCOME','EXPENSE') NOT NULL,
  `description` TEXT,
  `balance` DECIMAL(14,2) NOT NULL DEFAULT 0,
  `is_active` TINYINT(1) NOT NULL DEFAULT 1,
  `created_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  `updated_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  INDEX `idx_aa_code` (`account_code`),
  INDEX `idx_aa_type` (`type`),
  INDEX `idx_aa_active` (`is_active`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE `accounting_transaction` (
  `id` CHAR(36) PRIMARY KEY,
  `transaction_number` VARCHAR(100) NOT NULL UNIQUE,
  `date` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  `reference` VARCHAR(255),
  `description` VARCHAR(1000),
  `status` ENUM('DRAFT','POSTED','VOIDED') NOT NULL DEFAULT 'DRAFT',
  `created_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  `updated_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  INDEX `idx_at_number` (`transaction_number`),
  INDEX `idx_at_date` (`date`),
  INDEX `idx_at_status` (`status`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE `journal_entry` (
  `id` CHAR(36) PRIMARY KEY,
  `transaction_id` CHAR(36) NOT NULL,
  `account_id` CHAR(36) NOT NULL,
  `debit` DECIMAL(14,2) NOT NULL DEFAULT 0,
  `credit` DECIMAL(14,2) NOT NULL DEFAULT 0,
  `description` VARCHAR(500),
  `created_by` CHAR(36) NOT NULL,
  `created_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  INDEX `idx_je_txn` (`transaction_id`),
  INDEX `idx_je_acct` (`account_id`),
  FOREIGN KEY (`transaction_id`) REFERENCES `accounting_transaction`(`id`) ON DELETE CASCADE,
  FOREIGN KEY (`account_id`) REFERENCES `accounting_account`(`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE `accounting_period_close` (
  `id` CHAR(36) PRIMARY KEY,
  `period_start` DATE NOT NULL,
  `period_end` DATE NOT NULL,
  `closed_by` CHAR(36) NOT NULL,
  `closed_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  `note` VARCHAR(500),
  UNIQUE KEY `uq_accounting_period` (`period_start`,`period_end`),
  FOREIGN KEY (`closed_by`) REFERENCES `user`(`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE `owner_distribution` (
  `id` CHAR(36) PRIMARY KEY,
  `distribution_number` VARCHAR(100) NOT NULL UNIQUE,
  `period_start` DATETIME NOT NULL,
  `period_end` DATETIME NOT NULL,
  `total_amount` DECIMAL(14,2) NOT NULL DEFAULT 0,
  `status` ENUM('DRAFT','PROPOSED','APPROVED','PAID','CANCELLED') NOT NULL DEFAULT 'DRAFT',
  `paid_at` DATETIME,
  `created_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  `updated_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  INDEX `idx_od_number` (`distribution_number`),
  INDEX `idx_od_period` (`period_start`),
  INDEX `idx_od_status` (`status`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE `ownership_record` (
  `id` CHAR(36) PRIMARY KEY,
  `owner_id` CHAR(36) NOT NULL,
  `shop_id` CHAR(36) NOT NULL,
  `ownership_percentage` DECIMAL(5,2) NOT NULL,
  `capital_contribution` DECIMAL(14,2) NOT NULL DEFAULT 0,
  `loan_amount` DECIMAL(14,2) NOT NULL DEFAULT 0,
  `created_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  `updated_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  UNIQUE KEY `uq_or` (`owner_id`, `shop_id`),
  INDEX `idx_or_owner` (`owner_id`),
  INDEX `idx_or_shop` (`shop_id`),
  FOREIGN KEY (`owner_id`) REFERENCES `user`(`id`) ON DELETE CASCADE,
  FOREIGN KEY (`shop_id`) REFERENCES `shop`(`id`) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE `notification` (
  `id` CHAR(36) PRIMARY KEY,
  `user_id` CHAR(36) NOT NULL,
  `title` VARCHAR(255) NOT NULL,
  `message` VARCHAR(1000) NOT NULL,
  `type` ENUM('INFO','SUCCESS','WARNING','ERROR') NOT NULL DEFAULT 'INFO',
  `is_read` TINYINT(1) NOT NULL DEFAULT 0,
  `read_at` DATETIME,
  `created_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  INDEX `idx_not_user` (`user_id`),
  INDEX `idx_not_read` (`is_read`),
  INDEX `idx_not_created` (`created_at`),
  FOREIGN KEY (`user_id`) REFERENCES `user`(`id`) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE `audit_log` (
  `id` CHAR(36) PRIMARY KEY,
  `user_id` CHAR(36),
  `user_role` VARCHAR(50),
  `action` VARCHAR(100) NOT NULL,
  `module` VARCHAR(100) NOT NULL,
  `record_id` CHAR(36),
  `previous_value` TEXT,
  `new_value` TEXT,
  `ip_address` VARCHAR(45),
  `created_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  INDEX `idx_al_user` (`user_id`),
  INDEX `idx_al_module` (`module`),
  INDEX `idx_al_created` (`created_at`),
  INDEX `idx_al_action` (`action`),
  FOREIGN KEY (`user_id`) REFERENCES `user`(`id`) ON DELETE SET NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE `document` (
  `id` CHAR(36) PRIMARY KEY,
  `name` VARCHAR(255) NOT NULL,
  `file_url` VARCHAR(500) NOT NULL,
  `file_type` VARCHAR(100),
  `file_size` INT,
  `entity_type` VARCHAR(100),
  `entity_id` CHAR(36),
  `uploaded_by_id` CHAR(36),
  `created_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  INDEX `idx_doc_entity` (`entity_type`, `entity_id`),
  INDEX `idx_doc_uploader` (`uploaded_by_id`),
  FOREIGN KEY (`uploaded_by_id`) REFERENCES `user`(`id`) ON DELETE SET NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE `system_setting` (
  `id` CHAR(36) PRIMARY KEY,
  `key` VARCHAR(100) NOT NULL UNIQUE,
  `value` TEXT NOT NULL,
  `description` TEXT,
  `category` VARCHAR(100),
  `updated_by` CHAR(36),
  `updated_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  INDEX `idx_ss_key` (`key`),
  INDEX `idx_ss_category` (`category`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- CCTV inventory. Secrets are encrypted by the application before reaching these BLOB columns.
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
