-- Accounting periods, maintenance history/due dates, and payment reconciliation.
ALTER TABLE `payment`
  ADD COLUMN `reconciled_at` DATETIME NULL,
  ADD COLUMN `reconciled_by` CHAR(36) NULL,
  ADD COLUMN `statement_reference` VARCHAR(255) NULL,
  ADD INDEX `idx_payment_reconciled` (`reconciled_at`),
  ADD CONSTRAINT `fk_payment_reconciler` FOREIGN KEY (`reconciled_by`) REFERENCES `user`(`id`) ON DELETE SET NULL;

ALTER TABLE `expense` ADD COLUMN `paid_at` DATETIME NULL;
ALTER TABLE `maintenance_ticket` ADD COLUMN `due_date` DATETIME NULL;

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

-- Preserve historical ticket state as the starting point for its audit trail.
INSERT INTO `maintenance_status_history` (`id`,`ticket_id`,`changed_by`,`from_status`,`to_status`,`note`,`created_at`)
SELECT UUID(), mt.id, mt.requester_id, NULL, mt.status, 'Status recorded when maintenance history was enabled', mt.created_at
FROM `maintenance_ticket` mt;

-- These standard accounts are used by automatic cash receipt and expense postings.
INSERT INTO `accounting_account` (`id`,`account_code`,`name`,`type`,`description`)
VALUES
  (UUID(),'AST-001','Cash and Bank','ASSET','Cash and bank payments'),
  (UUID(),'INC-001','Rent Income','INCOME','Rent receipts'),
  (UUID(),'EXP-001','Operating Expenses','EXPENSE','Paid operating expenses')
ON DUPLICATE KEY UPDATE `account_code`=VALUES(`account_code`);
