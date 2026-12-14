USE ragalearn;
DELIMITER //
CREATE PROCEDURE get_user_leaderboard(IN p_exam_id INT) BEGIN SELECT * FROM user_leaderboard_view WHERE exam_id=p_exam_id ORDER BY exam_rank,user_name; END//
CREATE PROCEDURE get_raga_performance(IN p_user_id INT,IN p_raga_id INT) BEGIN SELECT * FROM raga_performance_view WHERE user_id=p_user_id AND raga_id=p_raga_id; END//
CREATE PROCEDURE get_user_progress(IN p_user_id INT) BEGIN SELECT * FROM user_progress_view WHERE user_id=p_user_id ORDER BY raga_id; END//
CREATE PROCEDURE get_quiz_history(IN p_user_id INT,IN p_raga_id INT) BEGIN SELECT * FROM `QUIZ_ATTEMPT` WHERE user_id=p_user_id AND raga_id=p_raga_id ORDER BY attempt_number; END//
CREATE PROCEDURE get_dashboard_statistics(IN p_user_id INT) BEGIN SELECT u.user_id,COALESCE(SUM(p.points),0) total_points,u.current_streak,COUNT(DISTINCT a.attempt_id) quiz_count,ROUND(AVG(a.score/a.total_questions*100),2) quiz_accuracy FROM `USER` u LEFT JOIN `POINTS_TRANSACTION` p ON p.user_id=u.user_id LEFT JOIN `QUIZ_ATTEMPT` a ON a.user_id=u.user_id WHERE u.user_id=p_user_id GROUP BY u.user_id,u.current_streak; END//
CREATE PROCEDURE get_student_performance(IN p_student_id INT) BEGIN SELECT * FROM teacher_student_progress_view WHERE user_id=p_student_id; SELECT * FROM user_progress_view WHERE user_id=p_student_id ORDER BY raga_id; SELECT * FROM `QUIZ_ATTEMPT` WHERE user_id=p_student_id ORDER BY attempted_on DESC; END//
CREATE PROCEDURE get_exam_statistics(IN p_exam_id INT) BEGIN SELECT exam_id,exam_name,COUNT(*) students,ROUND(AVG(quiz_accuracy),2) average_quiz_accuracy,ROUND(AVG(exam_completion_percentage),2) average_exam_completion FROM teacher_student_progress_view WHERE exam_id=p_exam_id GROUP BY exam_id,exam_name; END//
DELIMITER ;
