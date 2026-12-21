
/*!40101 SET @OLD_CHARACTER_SET_CLIENT=@@CHARACTER_SET_CLIENT */;
/*!40101 SET @OLD_CHARACTER_SET_RESULTS=@@CHARACTER_SET_RESULTS */;
/*!40101 SET @OLD_COLLATION_CONNECTION=@@COLLATION_CONNECTION */;
/*!50503 SET NAMES utf8mb4 */;
/*!40103 SET @OLD_TIME_ZONE=@@TIME_ZONE */;
/*!40103 SET TIME_ZONE='+00:00' */;
/*!40014 SET @OLD_UNIQUE_CHECKS=@@UNIQUE_CHECKS, UNIQUE_CHECKS=0 */;
/*!40014 SET @OLD_FOREIGN_KEY_CHECKS=@@FOREIGN_KEY_CHECKS, FOREIGN_KEY_CHECKS=0 */;
/*!40101 SET @OLD_SQL_MODE=@@SQL_MODE, SQL_MODE='NO_AUTO_VALUE_ON_ZERO' */;
/*!40111 SET @OLD_SQL_NOTES=@@SQL_NOTES, SQL_NOTES=0 */;
DROP TABLE IF EXISTS `chat_message`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!50503 SET character_set_client = utf8mb4 */;
CREATE TABLE `chat_message` (
  `id` int NOT NULL AUTO_INCREMENT,
  `conversation_id` int NOT NULL,
  `sender_type` varchar(20) NOT NULL,
  `message_type` varchar(30) NOT NULL DEFAULT 'text',
  `text_content` longtext,
  `audio_file` varchar(255) DEFAULT NULL,
  `image_file` varchar(255) DEFAULT NULL,
  `duration` int DEFAULT NULL,
  `waveform` longtext,
  `is_read` tinyint(1) NOT NULL DEFAULT '0',
  `order_status` varchar(20) NOT NULL DEFAULT 'pending',
  `commitment_coins_locked` int NOT NULL DEFAULT '0',
  `is_customer_confirmed` tinyint(1) NOT NULL DEFAULT '0',
  `is_pack_confirmed` tinyint(1) NOT NULL DEFAULT '0',
  `is_coins_refunded` tinyint(1) NOT NULL DEFAULT '0',
  `pack_confirmed_at` datetime(6) DEFAULT NULL,
  `expires_at` datetime(6) DEFAULT NULL,
  `timestamp` datetime(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  `is_picked_up` tinyint(1) NOT NULL DEFAULT '0',
  PRIMARY KEY (`id`),
  KEY `idx_chat_msg_conv_time` (`conversation_id`,`timestamp`),
  CONSTRAINT `fk_chat_msg_conversation` FOREIGN KEY (`conversation_id`) REFERENCES `conversation` (`id`) ON DELETE CASCADE ON UPDATE RESTRICT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
DROP TABLE IF EXISTS `coin_transaction`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!50503 SET character_set_client = utf8mb4 */;
CREATE TABLE `coin_transaction` (
  `transaction_id` int NOT NULL AUTO_INCREMENT,
  `end_user_id` int NOT NULL,
  `amount` int NOT NULL,
  `transaction_type` varchar(50) NOT NULL,
  `reference_order_id` int DEFAULT NULL,
  `note` varchar(255) DEFAULT NULL,
  `created_at` datetime(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  PRIMARY KEY (`transaction_id`),
  KEY `idx_ct_enduser` (`end_user_id`,`created_at`),
  CONSTRAINT `fk_ct_enduser` FOREIGN KEY (`end_user_id`) REFERENCES `end_user` (`end_user_id`) ON DELETE CASCADE ON UPDATE RESTRICT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
DROP TABLE IF EXISTS `commitment`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!50503 SET character_set_client = utf8mb4 */;
CREATE TABLE `commitment` (
  `commitment_id` int NOT NULL AUTO_INCREMENT,
  `bill_no` varchar(100) NOT NULL,
  `supplierbillid` int DEFAULT NULL,
  `company_id` int DEFAULT NULL,
  `supplier_id` int DEFAULT NULL,
  `previous_due_date` varchar(50) NOT NULL DEFAULT '',
  `new_due_date` varchar(50) NOT NULL DEFAULT '',
  `bill_due_date` date DEFAULT NULL,
  `extension_days` int NOT NULL DEFAULT '0',
  `narration` varchar(500) DEFAULT NULL,
  `created_at` datetime(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  `updated_at` datetime(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
  PRIMARY KEY (`commitment_id`),
  KEY `idx_commitment_bill_no` (`bill_no`),
  KEY `idx_commitment_sb` (`supplierbillid`),
  KEY `idx_commitment_company` (`company_id`),
  KEY `idx_commitment_supplier` (`supplier_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
DROP TABLE IF EXISTS `company`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!50503 SET character_set_client = utf8mb4 */;
CREATE TABLE `company` (
  `companyid` int NOT NULL AUTO_INCREMENT,
  `company_name` varchar(500) NOT NULL,
  `company_address` varchar(500) DEFAULT NULL,
  `company_phone` varchar(200) NOT NULL,
  `company_logo_path` varchar(200) DEFAULT NULL,
  `company_coordinates` varchar(200) DEFAULT NULL,
  `company_gst` varchar(200) DEFAULT NULL,
  `coins_balance` int NOT NULL DEFAULT '1000',
  `premium_tokens_balance` int NOT NULL DEFAULT '500',
  `company_category_id` int DEFAULT NULL,
  PRIMARY KEY (`companyid`),
  KEY `fk_company_category` (`company_category_id`),
  CONSTRAINT `fk_company_category` FOREIGN KEY (`company_category_id`) REFERENCES `company_category` (`company_category_id`) ON DELETE SET NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
DROP TABLE IF EXISTS `company_category`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!50503 SET character_set_client = utf8mb4 */;
CREATE TABLE `company_category` (
  `company_category_id` int NOT NULL AUTO_INCREMENT,
  `company_category_name` varchar(200) NOT NULL,
  PRIMARY KEY (`company_category_id`),
  UNIQUE KEY `company_category_name` (`company_category_name`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
DROP TABLE IF EXISTS `company_image`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!50503 SET character_set_client = utf8mb4 */;
CREATE TABLE `company_image` (
  `id` int NOT NULL AUTO_INCREMENT,
  `companyid` int NOT NULL,
  `image_path` varchar(500) NOT NULL,
  `created_at` datetime DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  KEY `fk_company_image_company` (`companyid`),
  CONSTRAINT `fk_company_image_company` FOREIGN KEY (`companyid`) REFERENCES `company` (`companyid`) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
DROP TABLE IF EXISTS `company_supplier_map`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!50503 SET character_set_client = utf8mb4 */;
CREATE TABLE `company_supplier_map` (
  `company_supplier_map_id` int NOT NULL AUTO_INCREMENT,
  `companyid` int NOT NULL,
  `supplierid` int NOT NULL,
  `is_active` tinyint(1) DEFAULT '1',
  `createdat` datetime DEFAULT CURRENT_TIMESTAMP,
  `active_slot` tinyint GENERATED ALWAYS AS ((case when (`is_active` = 1) then 1 else NULL end)) STORED,
  PRIMARY KEY (`company_supplier_map_id`),
  UNIQUE KEY `uq_csm_active_pair` (`companyid`,`supplierid`,`active_slot`),
  KEY `supplierid` (`supplierid`),
  CONSTRAINT `company_supplier_map_ibfk_1` FOREIGN KEY (`companyid`) REFERENCES `company` (`companyid`),
  CONSTRAINT `company_supplier_map_ibfk_2` FOREIGN KEY (`supplierid`) REFERENCES `supplier` (`supplierid`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
DROP TABLE IF EXISTS `company_user`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!50503 SET character_set_client = utf8mb4 */;
CREATE TABLE `company_user` (
  `company_user_id` int NOT NULL AUTO_INCREMENT,
  `company_user_name` varchar(200) NOT NULL,
  `company_user_password` varchar(500) NOT NULL,
  `companyid` int DEFAULT NULL,
  PRIMARY KEY (`company_user_id`),
  KEY `companyid` (`companyid`),
  CONSTRAINT `company_user_ibfk_1` FOREIGN KEY (`companyid`) REFERENCES `company` (`companyid`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
DROP TABLE IF EXISTS `conversation`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!50503 SET character_set_client = utf8mb4 */;
CREATE TABLE `conversation` (
  `id` int NOT NULL AUTO_INCREMENT,
  `companyid` int NOT NULL,
  `end_user_id` int DEFAULT NULL,
  `supplierid` int DEFAULT NULL,
  `supplier_user_id` int DEFAULT NULL,
  `executiveid` int DEFAULT NULL,
  `conversation_type` varchar(50) NOT NULL DEFAULT 'customer',
  `connection_status` varchar(20) NOT NULL DEFAULT 'none',
  `created_at` datetime(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  `updated_at` datetime(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
  `trusted_customer` tinyint(1) NOT NULL DEFAULT '0',
  PRIMARY KEY (`id`),
  KEY `idx_conv_company_type_upd` (`companyid`,`conversation_type`,`updated_at`),
  KEY `idx_conv_enduser` (`end_user_id`),
  KEY `idx_conv_supplier` (`supplierid`),
  KEY `idx_conv_supplier_user` (`supplier_user_id`),
  KEY `idx_conv_executive` (`executiveid`),
  CONSTRAINT `fk_conv_company` FOREIGN KEY (`companyid`) REFERENCES `company` (`companyid`) ON DELETE CASCADE ON UPDATE RESTRICT,
  CONSTRAINT `fk_conv_enduser` FOREIGN KEY (`end_user_id`) REFERENCES `end_user` (`end_user_id`) ON DELETE SET NULL ON UPDATE RESTRICT,
  CONSTRAINT `fk_conv_executive` FOREIGN KEY (`executiveid`) REFERENCES `supplier_executive` (`executiveid`) ON DELETE SET NULL ON UPDATE RESTRICT,
  CONSTRAINT `fk_conv_supplier` FOREIGN KEY (`supplierid`) REFERENCES `supplier` (`supplierid`) ON DELETE SET NULL ON UPDATE RESTRICT,
  CONSTRAINT `fk_conv_supplier_user` FOREIGN KEY (`supplier_user_id`) REFERENCES `supplier_user` (`supplier_user_id`) ON DELETE SET NULL ON UPDATE RESTRICT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
DROP TABLE IF EXISTS `customer`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!50503 SET character_set_client = utf8mb4 */;
CREATE TABLE `customer` (
  `customerid` int NOT NULL AUTO_INCREMENT,
  `customername` varchar(200) NOT NULL,
  `customerphonenumber` varchar(20) DEFAULT NULL,
  `customeraddress` varchar(500) DEFAULT NULL,
  `customeremail` varchar(200) DEFAULT NULL,
  `customercurrentbal` decimal(18,2) DEFAULT '0.00',
  `customeropeningbal` decimal(18,2) DEFAULT '0.00',
  `customerpincode` varchar(20) DEFAULT NULL,
  `customergst` varchar(50) DEFAULT NULL,
  `customerstate` varchar(100) DEFAULT NULL,
  `customerpanno` varchar(20) DEFAULT NULL,
  `companyid` int NOT NULL,
  PRIMARY KEY (`customerid`),
  KEY `idx_cust_company` (`companyid`),
  KEY `idx_cust_phone` (`customerphonenumber`),
  CONSTRAINT `fk_cust_company` FOREIGN KEY (`companyid`) REFERENCES `company` (`companyid`) ON DELETE CASCADE ON UPDATE RESTRICT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
DROP TABLE IF EXISTS `customer_order`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!50503 SET character_set_client = utf8mb4 */;
CREATE TABLE `customer_order` (
  `order_id` int NOT NULL AUTO_INCREMENT,
  `companyid` int NOT NULL,
  `end_user_id` int NOT NULL,
  `conversation_id` int DEFAULT NULL,
  `chat_message_id` int DEFAULT NULL,
  `order_status` varchar(30) NOT NULL DEFAULT 'pending',
  `note` varchar(500) DEFAULT NULL,
  `commitment_coins_locked` int NOT NULL DEFAULT '0',
  `is_customer_confirmed` tinyint(1) NOT NULL DEFAULT '0',
  `is_pack_confirmed` tinyint(1) NOT NULL DEFAULT '0',
  `is_coins_refunded` tinyint(1) NOT NULL DEFAULT '0',
  `pack_confirmed_at` datetime(6) DEFAULT NULL,
  `expires_at` datetime(6) DEFAULT NULL,
  `created_at` datetime(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  `updated_at` datetime(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
  PRIMARY KEY (`order_id`),
  KEY `idx_co_company_status` (`companyid`,`order_status`,`created_at`),
  KEY `idx_co_enduser_created` (`end_user_id`,`created_at`),
  KEY `idx_co_conversation` (`conversation_id`),
  KEY `idx_co_chat_message` (`chat_message_id`),
  CONSTRAINT `fk_co_chat_message` FOREIGN KEY (`chat_message_id`) REFERENCES `chat_message` (`id`) ON DELETE SET NULL ON UPDATE RESTRICT,
  CONSTRAINT `fk_co_company` FOREIGN KEY (`companyid`) REFERENCES `company` (`companyid`) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT `fk_co_conversation` FOREIGN KEY (`conversation_id`) REFERENCES `conversation` (`id`) ON DELETE SET NULL ON UPDATE RESTRICT,
  CONSTRAINT `fk_co_enduser` FOREIGN KEY (`end_user_id`) REFERENCES `end_user` (`end_user_id`) ON DELETE RESTRICT ON UPDATE RESTRICT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
DROP TABLE IF EXISTS `customer_order_item`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!50503 SET character_set_client = utf8mb4 */;
CREATE TABLE `customer_order_item` (
  `item_id` int NOT NULL AUTO_INCREMENT,
  `order_id` int NOT NULL,
  `product_map_id` int DEFAULT NULL,
  `supplier_product_id` int DEFAULT NULL,
  `global_product_id` int DEFAULT NULL,
  `product_name_snapshot` varchar(200) NOT NULL,
  `unit_name_snapshot` varchar(100) DEFAULT NULL,
  `quantity` int NOT NULL DEFAULT '1',
  PRIMARY KEY (`item_id`),
  KEY `idx_coi_order` (`order_id`),
  KEY `idx_coi_product_map` (`product_map_id`),
  KEY `idx_coi_supplier_product` (`supplier_product_id`),
  KEY `idx_coi_global_product` (`global_product_id`),
  CONSTRAINT `fk_coi_global_product` FOREIGN KEY (`global_product_id`) REFERENCES `global_product` (`global_product_id`) ON DELETE SET NULL ON UPDATE RESTRICT,
  CONSTRAINT `fk_coi_order` FOREIGN KEY (`order_id`) REFERENCES `customer_order` (`order_id`) ON DELETE CASCADE ON UPDATE RESTRICT,
  CONSTRAINT `fk_coi_product_map` FOREIGN KEY (`product_map_id`) REFERENCES `product_mapping` (`product_map_id`) ON DELETE SET NULL ON UPDATE RESTRICT,
  CONSTRAINT `fk_coi_supplier_product` FOREIGN KEY (`supplier_product_id`) REFERENCES `supplier_products` (`supplier_product_id`) ON DELETE SET NULL ON UPDATE RESTRICT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
DROP TABLE IF EXISTS `customerbill`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!50503 SET character_set_client = utf8mb4 */;
CREATE TABLE `customerbill` (
  `customerbillid` int NOT NULL AUTO_INCREMENT,
  `customerid` int NOT NULL,
  `customerbillno` varchar(100) NOT NULL,
  `customerbilldate` date NOT NULL,
  `customerbillamount` decimal(18,2) NOT NULL DEFAULT '0.00',
  `customerbillduedate` date DEFAULT NULL,
  `paidamount` decimal(18,2) DEFAULT '0.00',
  `balance` decimal(18,2) DEFAULT '0.00',
  `narration` varchar(500) DEFAULT NULL,
  `customerbilltype` varchar(100) DEFAULT NULL,
  PRIMARY KEY (`customerbillid`),
  KEY `idx_cb_customer_date` (`customerid`,`customerbilldate`),
  KEY `idx_cb_billno` (`customerbillno`),
  CONSTRAINT `fk_cb_customer` FOREIGN KEY (`customerid`) REFERENCES `customer` (`customerid`) ON DELETE CASCADE ON UPDATE RESTRICT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
DROP TABLE IF EXISTS `device_fcm_token`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!50503 SET character_set_client = utf8mb4 */;
CREATE TABLE `device_fcm_token` (
  `id` int NOT NULL AUTO_INCREMENT,
  `user_id` int NOT NULL,
  `user_type` varchar(50) NOT NULL,
  `fcm_token` varchar(500) NOT NULL,
  `updated_at` datetime(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
  PRIMARY KEY (`id`),
  UNIQUE KEY `uq_fcm_user_type` (`user_id`,`user_type`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
DROP TABLE IF EXISTS `due_date_extension_otp`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!50503 SET character_set_client = utf8mb4 */;
CREATE TABLE `due_date_extension_otp` (
  `id` int NOT NULL AUTO_INCREMENT,
  `company_id` int NOT NULL,
  `supplier_id` int NOT NULL,
  `bill_id` int NOT NULL,
  `bill_no` varchar(100) NOT NULL,
  `otp_code` varchar(6) NOT NULL,
  `new_due_date` date NOT NULL,
  `extension_days` int NOT NULL,
  `token_cost` int NOT NULL,
  `created_at` datetime DEFAULT CURRENT_TIMESTAMP,
  `expires_at` datetime NOT NULL,
  `is_used` tinyint(1) NOT NULL DEFAULT '0',
  PRIMARY KEY (`id`),
  KEY `idx_otp_lookup` (`company_id`,`bill_id`,`is_used`,`expires_at`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
DROP TABLE IF EXISTS `end_user`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!50503 SET character_set_client = utf8mb4 */;
CREATE TABLE `end_user` (
  `end_user_id` int NOT NULL AUTO_INCREMENT,
  `end_user_name` varchar(200) NOT NULL,
  `end_user_password` varchar(200) NOT NULL,
  `end_user_phone` varchar(200) NOT NULL,
  `end_user_email` varchar(200) DEFAULT NULL,
  `end_user_address` varchar(200) DEFAULT NULL,
  `coins_balance` int NOT NULL DEFAULT '1000',
  `is_verified_customer` tinyint(1) NOT NULL DEFAULT '1',
  `completed_orders_count` int NOT NULL DEFAULT '0',
  PRIMARY KEY (`end_user_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
DROP TABLE IF EXISTS `executive_allocation`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!50503 SET character_set_client = utf8mb4 */;
CREATE TABLE `executive_allocation` (
  `allocation_id` int NOT NULL AUTO_INCREMENT,
  `companyid` int NOT NULL,
  `executiveid` int NOT NULL,
  `allocated_at` datetime(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  PRIMARY KEY (`allocation_id`),
  UNIQUE KEY `uq_ea_exec_company` (`executiveid`,`companyid`),
  KEY `idx_ea_company` (`companyid`),
  CONSTRAINT `fk_ea_company` FOREIGN KEY (`companyid`) REFERENCES `company` (`companyid`) ON DELETE CASCADE ON UPDATE RESTRICT,
  CONSTRAINT `fk_ea_executive` FOREIGN KEY (`executiveid`) REFERENCES `supplier_executive` (`executiveid`) ON DELETE CASCADE ON UPDATE RESTRICT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
DROP TABLE IF EXISTS `global_product`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!50503 SET character_set_client = utf8mb4 */;
CREATE TABLE `global_product` (
  `global_product_id` int NOT NULL AUTO_INCREMENT,
  `global_product_name` varchar(200) NOT NULL,
  `unitid` int DEFAULT NULL,
  `subcategoryid` int DEFAULT NULL,
  `global_image_path` varchar(500) DEFAULT NULL,
  `createdat` datetime DEFAULT NULL,
  PRIMARY KEY (`global_product_id`),
  KEY `unitid` (`unitid`),
  KEY `subcategoryid` (`subcategoryid`),
  CONSTRAINT `global_product_ibfk_1` FOREIGN KEY (`unitid`) REFERENCES `productunit` (`unitid`),
  CONSTRAINT `global_product_ibfk_2` FOREIGN KEY (`subcategoryid`) REFERENCES `subcategory` (`subcategoryid`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
DROP TABLE IF EXISTS `maincategory`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!50503 SET character_set_client = utf8mb4 */;
CREATE TABLE `maincategory` (
  `maincategoryid` int NOT NULL AUTO_INCREMENT,
  `maincategoryname` varchar(200) NOT NULL,
  PRIMARY KEY (`maincategoryid`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
DROP TABLE IF EXISTS `premium_token_transaction`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!50503 SET character_set_client = utf8mb4 */;
CREATE TABLE `premium_token_transaction` (
  `id` int NOT NULL AUTO_INCREMENT,
  `companyid` int DEFAULT NULL,
  `supplierid` int DEFAULT NULL,
  `supplier_user_id` int DEFAULT NULL,
  `bill_no` varchar(100) DEFAULT NULL,
  `bill_id` int DEFAULT NULL,
  `amount` int NOT NULL,
  `transaction_type` varchar(50) NOT NULL DEFAULT 'due_date_extension',
  `company_balance_after` int DEFAULT NULL,
  `supplier_balance_after` int DEFAULT NULL,
  `extension_days` int DEFAULT NULL,
  `executive_id` int DEFAULT NULL,
  `note` varchar(255) DEFAULT NULL,
  `created_at` datetime(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  PRIMARY KEY (`id`),
  KEY `idx_ptt_company` (`companyid`,`created_at`),
  KEY `idx_ptt_supplier` (`supplierid`,`created_at`),
  KEY `idx_ptt_bill_no` (`bill_no`),
  KEY `fk_ptt_su` (`supplier_user_id`),
  CONSTRAINT `fk_ptt_company` FOREIGN KEY (`companyid`) REFERENCES `company` (`companyid`) ON DELETE SET NULL ON UPDATE RESTRICT,
  CONSTRAINT `fk_ptt_su` FOREIGN KEY (`supplier_user_id`) REFERENCES `supplier_user` (`supplier_user_id`) ON DELETE SET NULL ON UPDATE RESTRICT,
  CONSTRAINT `fk_ptt_supplier` FOREIGN KEY (`supplierid`) REFERENCES `supplier` (`supplierid`) ON DELETE SET NULL ON UPDATE RESTRICT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
DROP TABLE IF EXISTS `product_mapping`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!50503 SET character_set_client = utf8mb4 */;
CREATE TABLE `product_mapping` (
  `product_map_id` int NOT NULL AUTO_INCREMENT,
  `supplier_product_id` int NOT NULL,
  `company_supplier_map_id` int NOT NULL,
  `company_product_name` varchar(200) DEFAULT NULL,
  PRIMARY KEY (`product_map_id`),
  UNIQUE KEY `uq_pm_map_sp` (`company_supplier_map_id`,`supplier_product_id`),
  KEY `supplier_product_id` (`supplier_product_id`),
  CONSTRAINT `product_mapping_ibfk_1` FOREIGN KEY (`supplier_product_id`) REFERENCES `supplier_products` (`supplier_product_id`),
  CONSTRAINT `product_mapping_ibfk_2` FOREIGN KEY (`company_supplier_map_id`) REFERENCES `company_supplier_map` (`company_supplier_map_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
/*!50003 SET @saved_cs_client      = @@character_set_client */ ;
/*!50003 SET @saved_cs_results     = @@character_set_results */ ;
/*!50003 SET @saved_col_connection = @@collation_connection */ ;
/*!50003 SET character_set_client  = utf8mb4 */ ;
/*!50003 SET character_set_results = utf8mb4 */ ;
/*!50003 SET collation_connection  = utf8mb4_0900_ai_ci */ ;
/*!50003 SET @saved_sql_mode       = @@sql_mode */ ;
/*!50003 SET sql_mode              = 'ONLY_FULL_GROUP_BY,STRICT_TRANS_TABLES,NO_ZERO_IN_DATE,NO_ZERO_DATE,ERROR_FOR_DIVISION_BY_ZERO,NO_ENGINE_SUBSTITUTION' */ ;
DELIMITER ;;
/*!50003 CREATE*/ /*!50017 */ /*!50003 TRIGGER `trg_pm_same_supplier_ins` BEFORE INSERT ON `product_mapping` FOR EACH ROW BEGIN
            DECLARE v_sp_sup INT;
            DECLARE v_map_sup INT;
            SELECT supplierid INTO v_sp_sup FROM supplier_products WHERE supplier_product_id = NEW.supplier_product_id;
            SELECT supplierid INTO v_map_sup FROM company_supplier_map WHERE company_supplier_map_id = NEW.company_supplier_map_id;
            IF v_sp_sup IS NULL OR v_map_sup IS NULL OR v_sp_sup <> v_map_sup THEN
                SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Cross-supplier product mapping is not allowed';
            END IF;
        END */;;
DELIMITER ;
/*!50003 SET sql_mode              = @saved_sql_mode */ ;
/*!50003 SET character_set_client  = @saved_cs_client */ ;
/*!50003 SET character_set_results = @saved_cs_results */ ;
/*!50003 SET collation_connection  = @saved_col_connection */ ;
/*!50003 SET @saved_cs_client      = @@character_set_client */ ;
/*!50003 SET @saved_cs_results     = @@character_set_results */ ;
/*!50003 SET @saved_col_connection = @@collation_connection */ ;
/*!50003 SET character_set_client  = utf8mb4 */ ;
/*!50003 SET character_set_results = utf8mb4 */ ;
/*!50003 SET collation_connection  = utf8mb4_0900_ai_ci */ ;
/*!50003 SET @saved_sql_mode       = @@sql_mode */ ;
/*!50003 SET sql_mode              = 'ONLY_FULL_GROUP_BY,STRICT_TRANS_TABLES,NO_ZERO_IN_DATE,NO_ZERO_DATE,ERROR_FOR_DIVISION_BY_ZERO,NO_ENGINE_SUBSTITUTION' */ ;
DELIMITER ;;
/*!50003 CREATE*/ /*!50017 */ /*!50003 TRIGGER `trg_pm_same_supplier_upd` BEFORE UPDATE ON `product_mapping` FOR EACH ROW BEGIN
            DECLARE v_sp_sup INT;
            DECLARE v_map_sup INT;
            SELECT supplierid INTO v_sp_sup FROM supplier_products WHERE supplier_product_id = NEW.supplier_product_id;
            SELECT supplierid INTO v_map_sup FROM company_supplier_map WHERE company_supplier_map_id = NEW.company_supplier_map_id;
            IF v_sp_sup IS NULL OR v_map_sup IS NULL OR v_sp_sup <> v_map_sup THEN
                SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Cross-supplier product mapping is not allowed';
            END IF;
        END */;;
DELIMITER ;
/*!50003 SET sql_mode              = @saved_sql_mode */ ;
/*!50003 SET character_set_client  = @saved_cs_client */ ;
/*!50003 SET character_set_results = @saved_cs_results */ ;
/*!50003 SET collation_connection  = @saved_col_connection */ ;
DROP TABLE IF EXISTS `productunit`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!50503 SET character_set_client = utf8mb4 */;
CREATE TABLE `productunit` (
  `unitid` int NOT NULL AUTO_INCREMENT,
  `unitname` varchar(200) NOT NULL,
  PRIMARY KEY (`unitid`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
DROP TABLE IF EXISTS `subcategory`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!50503 SET character_set_client = utf8mb4 */;
CREATE TABLE `subcategory` (
  `subcategoryid` int NOT NULL AUTO_INCREMENT,
  `maincategoryid` int DEFAULT NULL,
  `subcategoryname` varchar(200) NOT NULL,
  PRIMARY KEY (`subcategoryid`),
  KEY `maincategoryid` (`maincategoryid`),
  CONSTRAINT `subcategory_ibfk_1` FOREIGN KEY (`maincategoryid`) REFERENCES `maincategory` (`maincategoryid`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
DROP TABLE IF EXISTS `supplier`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!50503 SET character_set_client = utf8mb4 */;
CREATE TABLE `supplier` (
  `supplierid` int NOT NULL AUTO_INCREMENT,
  `supplier_name` varchar(200) NOT NULL,
  `supplier_address` varchar(200) DEFAULT NULL,
  `supplier_phone` varchar(200) NOT NULL,
  `supplier_logo_path` varchar(200) DEFAULT NULL,
  `supplier_coordinates` varchar(200) DEFAULT NULL,
  `supplier_gst` varchar(200) DEFAULT NULL,
  `coins_balance` int NOT NULL DEFAULT '0',
  `premium_tokens_balance` int NOT NULL DEFAULT '0',
  PRIMARY KEY (`supplierid`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
DROP TABLE IF EXISTS `supplier_excel_pending_bills`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!50503 SET character_set_client = utf8mb4 */;
CREATE TABLE `supplier_excel_pending_bills` (
  `id` int NOT NULL AUTO_INCREMENT,
  `supplier_user_id` int NOT NULL,
  `supplierid` int DEFAULT NULL,
  `customer_gst` varchar(50) NOT NULL,
  `customer_name` varchar(200) NOT NULL DEFAULT '',
  `bill_no` varchar(100) NOT NULL,
  `bill_date` date NOT NULL,
  `due_date` date DEFAULT NULL,
  `bill_amount` decimal(18,2) NOT NULL,
  `paid_amount` decimal(18,2) NOT NULL DEFAULT '0.00',
  `balance` decimal(18,2) NOT NULL DEFAULT '0.00',
  `bill_type` varchar(100) NOT NULL DEFAULT 'Purchase',
  `narration` varchar(500) NOT NULL DEFAULT '',
  `status` varchar(20) NOT NULL DEFAULT 'pending',
  `mapped_company_id` int DEFAULT NULL,
  `mapped_at` datetime(6) DEFAULT NULL,
  `created_at` datetime(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  `updated_at` datetime(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
  PRIMARY KEY (`id`),
  UNIQUE KEY `uq_sepb_su_gst_bill` (`supplier_user_id`,`customer_gst`,`bill_no`),
  KEY `idx_sepb_gst` (`customer_gst`),
  KEY `idx_sepb_supplier` (`supplierid`),
  KEY `idx_sepb_mapped_company` (`mapped_company_id`),
  CONSTRAINT `fk_sepb_company` FOREIGN KEY (`mapped_company_id`) REFERENCES `company` (`companyid`) ON DELETE SET NULL ON UPDATE RESTRICT,
  CONSTRAINT `fk_sepb_su` FOREIGN KEY (`supplier_user_id`) REFERENCES `supplier_user` (`supplier_user_id`) ON DELETE CASCADE ON UPDATE RESTRICT,
  CONSTRAINT `fk_sepb_supplier` FOREIGN KEY (`supplierid`) REFERENCES `supplier` (`supplierid`) ON DELETE SET NULL ON UPDATE RESTRICT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
DROP TABLE IF EXISTS `supplier_executive`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!50503 SET character_set_client = utf8mb4 */;
CREATE TABLE `supplier_executive` (
  `executiveid` int NOT NULL AUTO_INCREMENT,
  `supplierid` int NOT NULL,
  `supplier_user_id` int DEFAULT NULL,
  `manager_id` int DEFAULT NULL,
  `executive_name` varchar(100) NOT NULL,
  `executive_username` varchar(100) NOT NULL,
  `executive_password` varchar(255) NOT NULL,
  `executive_phone` varchar(20) DEFAULT NULL,
  `created_at` datetime(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  PRIMARY KEY (`executiveid`),
  UNIQUE KEY `uq_se_username` (`executive_username`),
  KEY `idx_se_supplier` (`supplierid`),
  KEY `idx_se_manager` (`manager_id`),
  KEY `idx_se_supplier_user` (`supplier_user_id`),
  CONSTRAINT `fk_se_manager` FOREIGN KEY (`manager_id`) REFERENCES `supplier_manager` (`manager_id`) ON DELETE SET NULL ON UPDATE RESTRICT,
  CONSTRAINT `fk_se_supplier` FOREIGN KEY (`supplierid`) REFERENCES `supplier` (`supplierid`) ON DELETE CASCADE ON UPDATE RESTRICT,
  CONSTRAINT `fk_se_supplier_user` FOREIGN KEY (`supplier_user_id`) REFERENCES `supplier_user` (`supplier_user_id`) ON DELETE SET NULL ON UPDATE RESTRICT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
DROP TABLE IF EXISTS `supplier_manager`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!50503 SET character_set_client = utf8mb4 */;
CREATE TABLE `supplier_manager` (
  `manager_id` int NOT NULL AUTO_INCREMENT,
  `supplierid` int NOT NULL,
  `supplier_user_id` int DEFAULT NULL,
  `manager_name` varchar(100) NOT NULL,
  `manager_username` varchar(100) NOT NULL,
  `manager_password` varchar(255) NOT NULL,
  `manager_phone` varchar(20) DEFAULT NULL,
  `manager_area` varchar(100) DEFAULT NULL,
  `created_at` datetime(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  PRIMARY KEY (`manager_id`),
  UNIQUE KEY `uq_sm_username` (`manager_username`),
  KEY `idx_sm_supplier` (`supplierid`),
  KEY `idx_sm_supplier_user` (`supplier_user_id`),
  CONSTRAINT `fk_sm_supplier` FOREIGN KEY (`supplierid`) REFERENCES `supplier` (`supplierid`) ON DELETE CASCADE ON UPDATE RESTRICT,
  CONSTRAINT `fk_sm_supplier_user` FOREIGN KEY (`supplier_user_id`) REFERENCES `supplier_user` (`supplier_user_id`) ON DELETE SET NULL ON UPDATE RESTRICT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
DROP TABLE IF EXISTS `supplier_order`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!50503 SET character_set_client = utf8mb4 */;
CREATE TABLE `supplier_order` (
  `order_id` int NOT NULL AUTO_INCREMENT,
  `companyid` int NOT NULL,
  `supplierid` int NOT NULL,
  `company_supplier_map_id` int DEFAULT NULL,
  `executive_id` int DEFAULT NULL,
  `conversation_id` int DEFAULT NULL,
  `chat_message_id` int DEFAULT NULL,
  `status` varchar(50) NOT NULL DEFAULT 'Pending',
  `note` varchar(500) DEFAULT NULL,
  `gps_latitude` decimal(10,7) DEFAULT NULL,
  `gps_longitude` decimal(10,7) DEFAULT NULL,
  `created_at` datetime(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  `updated_at` datetime(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
  PRIMARY KEY (`order_id`),
  KEY `idx_so_company_created` (`companyid`,`created_at`),
  KEY `idx_so_supplier_status` (`supplierid`,`status`,`created_at`),
  KEY `idx_so_map` (`company_supplier_map_id`),
  KEY `idx_so_executive` (`executive_id`),
  KEY `idx_so_conversation` (`conversation_id`),
  KEY `idx_so_chat_message` (`chat_message_id`),
  CONSTRAINT `fk_so_chat_message` FOREIGN KEY (`chat_message_id`) REFERENCES `chat_message` (`id`) ON DELETE SET NULL ON UPDATE RESTRICT,
  CONSTRAINT `fk_so_company` FOREIGN KEY (`companyid`) REFERENCES `company` (`companyid`) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT `fk_so_conversation` FOREIGN KEY (`conversation_id`) REFERENCES `conversation` (`id`) ON DELETE SET NULL ON UPDATE RESTRICT,
  CONSTRAINT `fk_so_executive` FOREIGN KEY (`executive_id`) REFERENCES `supplier_executive` (`executiveid`) ON DELETE SET NULL ON UPDATE RESTRICT,
  CONSTRAINT `fk_so_map` FOREIGN KEY (`company_supplier_map_id`) REFERENCES `company_supplier_map` (`company_supplier_map_id`) ON DELETE SET NULL ON UPDATE RESTRICT,
  CONSTRAINT `fk_so_supplier` FOREIGN KEY (`supplierid`) REFERENCES `supplier` (`supplierid`) ON DELETE RESTRICT ON UPDATE RESTRICT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
DROP TABLE IF EXISTS `supplier_order_item`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!50503 SET character_set_client = utf8mb4 */;
CREATE TABLE `supplier_order_item` (
  `item_id` int NOT NULL AUTO_INCREMENT,
  `order_id` int NOT NULL,
  `product_map_id` int DEFAULT NULL,
  `supplier_product_id` int DEFAULT NULL,
  `global_product_id` int DEFAULT NULL,
  `product_name_snapshot` varchar(200) NOT NULL,
  `unit_name_snapshot` varchar(100) DEFAULT NULL,
  `quantity` int NOT NULL DEFAULT '1',
  PRIMARY KEY (`item_id`),
  KEY `idx_soi_order` (`order_id`),
  KEY `idx_soi_product_map` (`product_map_id`),
  KEY `idx_soi_supplier_product` (`supplier_product_id`),
  KEY `idx_soi_global_product` (`global_product_id`),
  CONSTRAINT `fk_soi_global_product` FOREIGN KEY (`global_product_id`) REFERENCES `global_product` (`global_product_id`) ON DELETE SET NULL ON UPDATE RESTRICT,
  CONSTRAINT `fk_soi_order` FOREIGN KEY (`order_id`) REFERENCES `supplier_order` (`order_id`) ON DELETE CASCADE ON UPDATE RESTRICT,
  CONSTRAINT `fk_soi_product_map` FOREIGN KEY (`product_map_id`) REFERENCES `product_mapping` (`product_map_id`) ON DELETE SET NULL ON UPDATE RESTRICT,
  CONSTRAINT `fk_soi_supplier_product` FOREIGN KEY (`supplier_product_id`) REFERENCES `supplier_products` (`supplier_product_id`) ON DELETE SET NULL ON UPDATE RESTRICT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
DROP TABLE IF EXISTS `supplier_products`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!50503 SET character_set_client = utf8mb4 */;
CREATE TABLE `supplier_products` (
  `supplier_product_id` int NOT NULL AUTO_INCREMENT,
  `supplier_product_name` varchar(200) NOT NULL,
  `global_product_id` int NOT NULL,
  `supplierid` int NOT NULL,
  PRIMARY KEY (`supplier_product_id`),
  UNIQUE KEY `uq_sp_supplier_global` (`supplierid`,`global_product_id`),
  KEY `global_product_id` (`global_product_id`),
  CONSTRAINT `fk_sp_supplier` FOREIGN KEY (`supplierid`) REFERENCES `supplier` (`supplierid`),
  CONSTRAINT `supplier_products_ibfk_1` FOREIGN KEY (`global_product_id`) REFERENCES `global_product` (`global_product_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
DROP TABLE IF EXISTS `supplier_user`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!50503 SET character_set_client = utf8mb4 */;
CREATE TABLE `supplier_user` (
  `supplier_user_id` int NOT NULL AUTO_INCREMENT,
  `supplier_user_name` varchar(200) NOT NULL,
  `supplier_user_password` varchar(500) NOT NULL,
  `supplierid` int DEFAULT NULL,
  `coins_balance` int NOT NULL DEFAULT '1000',
  `premium_tokens_balance` int NOT NULL DEFAULT '0',
  PRIMARY KEY (`supplier_user_id`),
  KEY `supplierid` (`supplierid`),
  CONSTRAINT `supplier_user_ibfk_1` FOREIGN KEY (`supplierid`) REFERENCES `supplier` (`supplierid`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
DROP TABLE IF EXISTS `supplierbill`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!50503 SET character_set_client = utf8mb4 */;
CREATE TABLE `supplierbill` (
  `supplierbillid` int NOT NULL AUTO_INCREMENT,
  `supplierid` int NOT NULL,
  `companyid` int DEFAULT NULL,
  `company_supplier_map_id` int DEFAULT NULL,
  `supplierbillno` varchar(100) NOT NULL,
  `supplierbilldate` date NOT NULL,
  `supplierbillamount` decimal(18,2) NOT NULL DEFAULT '0.00',
  `supplierbillduedate` date DEFAULT NULL,
  `paidamount` decimal(18,2) DEFAULT '0.00',
  `balance` decimal(18,2) DEFAULT '0.00',
  `narration` varchar(500) DEFAULT NULL,
  `supplierbilltype` varchar(100) DEFAULT NULL,
  PRIMARY KEY (`supplierbillid`),
  KEY `idx_sb_supplier_date` (`supplierid`,`supplierbilldate`),
  KEY `idx_sb_company_date` (`companyid`,`supplierbilldate`),
  KEY `idx_sb_map` (`company_supplier_map_id`),
  KEY `idx_sb_billno` (`supplierbillno`),
  CONSTRAINT `fk_sb_company` FOREIGN KEY (`companyid`) REFERENCES `company` (`companyid`) ON DELETE SET NULL ON UPDATE RESTRICT,
  CONSTRAINT `fk_sb_map` FOREIGN KEY (`company_supplier_map_id`) REFERENCES `company_supplier_map` (`company_supplier_map_id`) ON DELETE SET NULL ON UPDATE RESTRICT,
  CONSTRAINT `fk_sb_supplier` FOREIGN KEY (`supplierid`) REFERENCES `supplier` (`supplierid`) ON DELETE CASCADE ON UPDATE RESTRICT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
/*!40101 SET character_set_client = @saved_cs_client */;
/*!40103 SET TIME_ZONE=@OLD_TIME_ZONE */;

/*!40101 SET SQL_MODE=@OLD_SQL_MODE */;
/*!40014 SET FOREIGN_KEY_CHECKS=@OLD_FOREIGN_KEY_CHECKS */;
/*!40014 SET UNIQUE_CHECKS=@OLD_UNIQUE_CHECKS */;
/*!40101 SET CHARACTER_SET_CLIENT=@OLD_CHARACTER_SET_CLIENT */;
/*!40101 SET CHARACTER_SET_RESULTS=@OLD_CHARACTER_SET_RESULTS */;
/*!40101 SET COLLATION_CONNECTION=@OLD_COLLATION_CONNECTION */;
/*!40111 SET SQL_NOTES=@OLD_SQL_NOTES */;

