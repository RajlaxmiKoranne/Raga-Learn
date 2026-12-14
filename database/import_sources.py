"""Import the supplied RagaLearn DOCX/PDF sources into the existing 10-table schema.

Usage (dry-run first):
  python database/import_sources.py --content-docx "...docx" --question-pdf "...pdf" --dry-run
  python database/import_sources.py --content-docx "...docx" --question-pdf "...pdf" --apply

The import keeps existing content/question IDs and historical progress/answers. Old lesson
rows are made optional, sourced sections are upserted, unused placeholder questions are
removed, and placeholders referenced by historical answers remain stored but out of the live quiz.
"""
import argparse, os, re, zipfile
from collections import Counter
from xml.etree import ElementTree as ET
from pypdf import PdfReader
import mysql.connector
from dotenv import load_dotenv

RAGAS = ['Bhoopali','Yaman','Khamaj','Durga','Bhairav','Bhageshree','Bhimpalasi','Kedar','Bihag','Tilak Kamod','Multani','Patdeep']
TOPICS = ['Raga Overview','Thaat / Jati / Vadi / Samvadi / Time','Aroh','Avaroh','Pakad / Main Ang','Identification / Important Features','Sthayi','Antara']
RESOURCE_TOPIC = 'Listen & Explore'
NS = {'w':'http://schemas.openxmlformats.org/wordprocessingml/2006/main'}

def docx_text(path):
    with zipfile.ZipFile(path) as archive:
        root = ET.fromstring(archive.read('word/document.xml'))
    return '\n'.join(''.join(node.text or '' for node in paragraph.findall('.//w:t', NS)) for paragraph in root.findall('.//w:p', NS))

def field(block, label, following):
    match = re.search(re.escape(label) + r'\s*(.*?)(?=\n(?:' + '|'.join(map(re.escape, following)) + r')\b|\Z)', block, re.S)
    if not match: raise ValueError(f'Missing {label}')
    return match.group(1).strip()

def parse_lessons(path):
    text = docx_text(path); lessons = {}
    for index, name in enumerate(RAGAS, 1):
        pattern = rf'{index}\. Raga {re.escape(name)}.*?(?=\n{index + 1}\. Raga |\nRagaLearn Sequential Unlocking Model)'
        match = re.search(pattern, text, re.S)
        if not match: raise ValueError(f'Cannot find lesson block for {name}')
        block = match.group(0)
        overview = f'Raga {name}\n\nExam\n{field(block, "Exam", ["Thaat"])}'
        fundamentals = '\n'.join([
            f'Thaat: {field(block,"Thaat",["Jati"])}', f'Jati: {field(block,"Jati",["Swaras"])}',
            f'Swaras: {field(block,"Swaras",["Vadi"])}', f'Vadi: {field(block,"Vadi",["Samvadi"])}',
            f'Samvadi: {field(block,"Samvadi",["Time"])}', f'Time: {field(block,"Time",["Aroh"])}'])
        lessons[name] = [overview, fundamentals,
            field(block,'Aroh',['Avaroh']), field(block,'Avaroh',['Pakad / Main Ang']),
            field(block,'Pakad / Main Ang',['Identification / Important Information:']),
            field(block,'Identification / Important Information:',['Sthayi:']),
            field(block,'Sthayi:',['Antara:']), field(block,'Antara:',['Suggested RagaLearn unlocking order:'])]
    return lessons

def normalized_pdf(path):
    raw = ' '.join((page.extract_text() or '') for page in PdfReader(path).pages)
    return ' '.join(raw.split())

def parse_questions(path):
    text = normalized_pdf(path); answer_at = text.find('Answer Key')
    if answer_at < 0: raise ValueError('Answer Key heading is missing')
    body, key = text[:answer_at], text[answer_at:]
    questions = {}
    for pos, name in enumerate(RAGAS):
        start = re.search(re.escape(name) + r'\s+1\.\s+', body)
        if not start: raise ValueError(f'Cannot find first question for {name}')
        candidates = [re.search(re.escape(next_name) + r'\s+1\.\s+', body[start.end():]) for next_name in RAGAS[pos + 1:]]
        ends = [start.end() + candidate.start() for candidate in candidates if candidate]
        section = body[start.start() + len(name) + 1:min(ends) if ends else len(body)]
        pattern = re.compile(r'(\d+)\.\s+(.*?)\s+A\.\s+(.*?)\s+B\.\s+(.*?)\s+C\.\s+(.*?)\s+D\.\s+(.*?)(?=\s+\d+\.\s+|\Z)')
        parsed = [(int(number), question.strip(), [a.strip(),b.strip(),c.strip(),d.strip()]) for number,question,a,b,c,d in pattern.findall(section)]
        if len(parsed) != 20 or [item[0] for item in parsed] != list(range(1,21)):
            raise ValueError(f'{name}: expected exactly 20 parseable MCQs, found {len(parsed)}')
        key_match = re.search(re.escape(name) + r'\s+((?:\d+\s*[-–]\s*[A-D]\s*){20})', key)
        if not key_match: raise ValueError(f'{name}: answer-key row is missing')
        answers = {int(n): choice for n,choice in re.findall(r'(\d+)\s*[-–]\s*([A-D])', key_match.group(1))}
        if set(answers) != set(range(1,21)): raise ValueError(f'{name}: incomplete answer key')
        questions[name] = [(question, options, answers[number]) for number,question,options in parsed]
    return questions

def db_config():
    load_dotenv(os.path.join(os.path.dirname(__file__), '..', 'backend', '.env'))
    return {'host':os.getenv('DB_HOST','localhost'),'port':int(os.getenv('DB_PORT','3306')),'user':os.getenv('DB_USER','root'),'password':os.getenv('DB_PASSWORD',''),'database':os.getenv('DB_NAME','ragalearn')}

def apply(lessons, bank):
    db = mysql.connector.connect(**db_config()); cursor = db.cursor(dictionary=True)
    try:
        placeholders=','.join(['%s']*len(RAGAS))
        # Retain legacy rows and their progress as history, but remove them from
        # the required learning path. Never delete IDs referenced by learners.
        cursor.execute(f'UPDATE `RAGA_CONTENT` SET is_mandatory=0 WHERE raga_id IN (SELECT raga_id FROM `RAGA` WHERE raga_name IN ({placeholders})) AND topic_type NOT IN ({",".join(["%s"]*len(TOPICS + [RESOURCE_TOPIC]))})', [*RAGAS, *TOPICS, RESOURCE_TOPIC])
        cursor.execute('UPDATE `RAGA_CONTENT` SET youtube_url=NULL WHERE topic_type<>%s',(RESOURCE_TOPIC,))
        cursor.execute(f'SELECT raga_id,raga_name FROM `RAGA` WHERE raga_name IN ({placeholders})', RAGAS)
        raga_rows = cursor.fetchall()
        for raga in raga_rows:
            for order,(topic,content) in enumerate(zip(TOPICS,lessons[raga['raga_name']]),1):
                cursor.execute('INSERT INTO `RAGA_CONTENT`(raga_id,topic_type,content_text,youtube_url,is_mandatory,display_order) VALUES(%s,%s,%s,NULL,1,%s) ON DUPLICATE KEY UPDATE content_text=VALUES(content_text),youtube_url=NULL,is_mandatory=1,display_order=VALUES(display_order)',(raga['raga_id'],topic,content,order))
            video_url = 'https://www.youtube.com/results?search_query=Raga+' + raga['raga_name'].replace(' ', '+')
            resource_text = f"Listen to {raga['raga_name']} and observe the characteristic phrases and melodic movement."
            cursor.execute('INSERT INTO `RAGA_CONTENT`(raga_id,topic_type,content_text,youtube_url,is_mandatory,display_order) VALUES(%s,%s,%s,%s,1,%s) ON DUPLICATE KEY UPDATE content_text=VALUES(content_text),youtube_url=VALUES(youtube_url),is_mandatory=1,display_order=VALUES(display_order)',(raga['raga_id'],RESOURCE_TOPIC,resource_text,video_url,len(TOPICS)+1))
            for index,(question,options,correct) in enumerate(bank[raga['raga_name']],1):
                cursor.execute('SELECT question_id FROM `QUESTION` WHERE raga_id=%s AND question_text=%s LIMIT 1',(raga['raga_id'],question))
                if cursor.fetchone(): continue
                cursor.execute('INSERT INTO `QUESTION`(raga_id,question_text,question_type,difficulty_level,is_daily_challenge) VALUES(%s,%s,"MCQ",%s,%s)',(raga['raga_id'],question,'Easy' if index<=7 else 'Medium' if index<=14 else 'Hard',index==1)); question_id=cursor.lastrowid
                cursor.executemany('INSERT INTO `OPTION`(question_id,option_text,is_correct) VALUES(%s,%s,%s)',[(question_id,opt,letter==correct) for letter,opt in zip('ABCD',options)])
        # Remove unused placeholder bank rows and their options. Keep any
        # question referenced by a historical answer so learner history stays valid.
        cursor.execute('DELETE q FROM `QUESTION` q WHERE EXISTS (SELECT 1 FROM `OPTION` o WHERE o.question_id=q.question_id AND o.option_text LIKE %s) AND NOT EXISTS (SELECT 1 FROM `USER_ANSWER` a WHERE a.question_id=q.question_id)',('Incorrect option %',))
        db.commit(); print(f'Imported {len(raga_rows)} exam-raga curricula, {len(raga_rows)*(len(TOPICS)+1)} required content rows (legacy rows retained), {len(raga_rows)*20} sourced questions and {len(raga_rows)*80} sourced options (historical questions retained).')
    except: db.rollback(); raise
    finally: cursor.close(); db.close()

def main():
    parser=argparse.ArgumentParser(); parser.add_argument('--content-docx',required=True); parser.add_argument('--question-pdf',required=True); parser.add_argument('--apply',action='store_true'); parser.add_argument('--dry-run',action='store_true'); args=parser.parse_args()
    lessons=parse_lessons(args.content_docx); bank=parse_questions(args.question_pdf)
    print(f'Validated source: {len(lessons)} unique ragas, {sum(map(len,lessons.values()))} content sections, {sum(map(len,bank.values()))} MCQs, {sum(len(q[1]) for rows in bank.values() for q in rows)} options.')
    if args.apply: apply(lessons,bank)
    elif not args.dry_run: print('No database changes. Re-run with --apply after reviewing this validation.')
if __name__ == '__main__': main()
