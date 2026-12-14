-- Allow staff repair tickets to identify a shared area without assigning a shop.
ALTER TABLE `maintenance_ticket`
  MODIFY COLUMN `shop_id` CHAR(36) NULL,
  ADD COLUMN `location` VARCHAR(255) NULL AFTER `shop_id`;
