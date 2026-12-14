USE ragalearn;
INSERT IGNORE INTO `ROLE`(role_id,role_name) VALUES (1,'STUDENT'),(2,'TEACHER');
INSERT IGNORE INTO `EXAM` (exam_name,description,display_order) VALUES ('Prarambhik','Foundation in Hindustani classical music',1),('Praveshika Pratham','Early graded study',2),('Praveshika Poorna','Intermediate foundation',3),('Madhyama Pratham','Developing artistry',4),('Madhyama Poorna','Advanced intermediate study',5),('Visharadh Pratham','Advanced performance study',6),('Visharadh Poorna','Senior performance study',7);
INSERT IGNORE INTO `RAGA`(exam_id,raga_name,description,display_order) VALUES (1,'Bhoopali','A pentatonic evening raga',1),(1,'Basic Alankar','Foundational swara-pattern practice',2),(2,'Yaman','A luminous evening raga',1),(2,'Khamaj','A graceful late-evening raga',2),(2,'Durga','A serene pentatonic raga',3),(3,'Bhairav','A meditative morning raga',1),(3,'Bhageshree','A romantic late-evening raga',2),(3,'Bhimpalasi','An afternoon raga',3),(4,'Kedar','A devotional night raga',1),(4,'Bihag','A bright night raga',2),(5,'Tilak Kamod','A playful evening raga',1),(5,'Bhairav','A meditative morning raga in this syllabus level',2),(6,'Multani','A contemplative afternoon raga',1),(7,'Patdeep','A tender afternoon raga',1);

-- The supplied DOCX/PDF are the source of truth for the 12 ragas. After this
-- structural seed, run import_sources.py to load their actual content and MCQs.
-- Basic Alankar is retained as the Prarambhik companion learning unit.
INSERT IGNORE INTO `RAGA_CONTENT`(raga_id,topic_type,content_text,youtube_url,is_mandatory,display_order)
SELECT r.raga_id,t.topic,t.content_text,NULL,TRUE,t.ord
FROM `RAGA` r CROSS JOIN (
  SELECT 'Alankar Overview' topic,'Basic Alankar introduces disciplined swara-pattern practice and steady voice placement.' content_text,1 ord UNION ALL
  SELECT 'Pattern Practice','Practise each pattern slowly, evenly and with clear swara pronunciation.',2 UNION ALL
  SELECT 'Ascending Pattern','Sing the assigned pattern in ascending order with a stable tonic.',3 UNION ALL
  SELECT 'Descending Pattern','Return through the same pattern in descending order without losing pitch control.',4
) t WHERE r.raga_name='Basic Alankar';
