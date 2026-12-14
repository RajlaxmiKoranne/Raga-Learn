USE ragalearn;
DELIMITER //
CREATE TRIGGER validate_answer_option BEFORE INSERT ON `USER_ANSWER` FOR EACH ROW BEGIN IF NOT EXISTS(SELECT 1 FROM `OPTION` o WHERE o.option_id=NEW.selected_option_id AND o.question_id=NEW.question_id) THEN SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT='Option does not belong to question'; END IF; END//
DELIMITER ;
