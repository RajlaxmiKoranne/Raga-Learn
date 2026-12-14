from flask import Flask,request,jsonify,g
from flask_cors import CORS
from werkzeug.security import generate_password_hash,check_password_hash
from functools import wraps
import mysql.connector,jwt,datetime,random,hmac,hashlib,json
from config import Config

app=Flask(__name__); app.config.from_object(Config); CORS(app,resources={r'/api/*':{'origins':['http://localhost:5173','http://127.0.0.1:5173']}})
def conn(): return mysql.connector.connect(**app.config['DB_CONFIG'])
def rows(cur): return cur.fetchall()
def error(msg,status=400): return jsonify({'error':msg}),status
def token_for(uid): return jwt.encode({'sub':str(uid),'exp':datetime.datetime.now(datetime.timezone.utc)+datetime.timedelta(days=7)},app.config['SECRET_KEY'],algorithm='HS256')
def reset_fingerprint(password_hash): return hmac.new(app.config['SECRET_KEY'].encode(),password_hash.encode(),hashlib.sha256).hexdigest()
def reset_token_for(user): return jwt.encode({'purpose':'password_reset','sub':str(user['user_id']),'fp':reset_fingerprint(user['password_hash']),'exp':datetime.datetime.now(datetime.timezone.utc)+datetime.timedelta(minutes=15)},app.config['SECRET_KEY'],algorithm='HS256')
def auth(fn):
 @wraps(fn)
 def wrapped(*a,**k):
  header=request.headers.get('Authorization','')
  if not header.startswith('Bearer '): return error('Authentication required',401)
  try: g.user_id=int(jwt.decode(header.split(' ',1)[1],app.config['SECRET_KEY'],algorithms=['HS256'])['sub'])
  except Exception: return error('Invalid or expired token',401)
  return fn(*a,**k)
 return wrapped
def teacher_required(fn):
 @wraps(fn)
 def wrapped(*a,**k):
  role=one('SELECT role.role_name FROM `USER` u JOIN `ROLE` role ON role.role_id=u.role_id WHERE u.user_id=%s',(g.user_id,))
  if not role or role['role_name']!='TEACHER': return error('Teacher access required',403)
  return fn(*a,**k)
 return wrapped
def one(sql,args=()):
 db=conn(); c=db.cursor(dictionary=True); c.execute(sql,args); x=c.fetchone(); c.close(); db.close(); return x
def many(sql,args=()):
 db=conn(); c=db.cursor(dictionary=True); c.execute(sql,args); x=rows(c); c.close(); db.close(); return x
def audit(cursor,entity_type,entity_id,action,old=None,new=None):
 cursor.execute('INSERT INTO `CONTENT_AUDIT`(teacher_id,entity_type,entity_id,action_type,old_value,new_value) VALUES(%s,%s,%s,%s,%s,%s)',(g.user_id,entity_type,entity_id,action,json.dumps(old) if old else None,json.dumps(new) if new else None))
def activity(db,user_id):
 c=db.cursor(dictionary=True); c.execute('SELECT current_streak,last_active_date FROM `USER` WHERE user_id=%s FOR UPDATE',(user_id,)); u=c.fetchone(); today=datetime.date.today()
 if u['last_active_date']!=today:
  streak=(u['current_streak']+1) if u['last_active_date']==today-datetime.timedelta(days=1) else 1
  c.execute('UPDATE `USER` SET current_streak=%s,last_active_date=%s WHERE user_id=%s',(streak,today,user_id))
 c.close()
def owns_raga(raga_id): return one('SELECT r.raga_id FROM `RAGA` r JOIN `USER` u ON u.exam_id=r.exam_id WHERE r.raga_id=%s AND u.user_id=%s',(raga_id,g.user_id))
def raga_unlocked(raga_id):
 r=one('SELECT r.exam_id,r.display_order FROM `RAGA` r JOIN `USER` u ON u.exam_id=r.exam_id WHERE r.raga_id=%s AND u.user_id=%s',(raga_id,g.user_id))
 if not r: return False
 if r['display_order']==1: return True
 previous=one('SELECT raga_id FROM `RAGA` WHERE exam_id=%s AND display_order=%s',(r['exam_id'],r['display_order']-1))
 return bool(previous and one('SELECT attempt_id FROM `QUIZ_ATTEMPT` WHERE user_id=%s AND raga_id=%s LIMIT 1',(g.user_id,previous['raga_id'])))
def complete_required(raga_id):
 x=one('SELECT COUNT(*) total,SUM(p.completed_at IS NOT NULL) done FROM `RAGA_CONTENT` c LEFT JOIN `USER_CONTENT_PROGRESS` p ON p.content_id=c.content_id AND p.user_id=%s WHERE c.raga_id=%s AND c.is_mandatory=1',(g.user_id,raga_id)); return x['total']==x['done']

@app.get('/api/health')
def health(): return {'status':'ok','service':'RagaLearn API'}
@app.post('/api/auth/register')
def register():
 d=request.get_json(silent=True) or {}; role_name=str(d.get('role','STUDENT')).upper()
 if role_name not in ('STUDENT','TEACHER'): return error('Role must be STUDENT or TEACHER')
 required=['name','email','password']
 if role_name=='STUDENT': required += ['level','exam_id']
 if any(not d.get(x) for x in required): return error('Name, email and password are required' if role_name=='TEACHER' else 'Name, email, password, level and exam are required')
 if len(d['password'])<6: return error('Password must be at least 6 characters')
 db=conn(); c=db.cursor(dictionary=True)
 try:
  c.execute('SELECT role_id FROM `ROLE` WHERE role_name=%s',(role_name,)); role=c.fetchone()
  if not role:return error('Requested role is not configured',400)
  if role_name=='STUDENT':
   c.execute('SELECT exam_id FROM `EXAM` WHERE exam_id=%s',(d['exam_id'],))
   if not c.fetchone(): return error('Exam not found',404)
   level,exam_id=d['level'].strip(),d['exam_id']
  else:
   # USER requires level and exam_id; teachers use the first configured exam only as a required profile value.
   c.execute('SELECT exam_id FROM `EXAM` ORDER BY display_order LIMIT 1'); default_exam=c.fetchone()
   if not default_exam:return error('No exam is configured',500)
   level,exam_id='Teacher',default_exam['exam_id']
  c.execute('INSERT INTO `USER`(name,email,password_hash,level,exam_id,role_id) VALUES(%s,%s,%s,%s,%s,%s)',(d['name'].strip(),d['email'].strip().lower(),generate_password_hash(d['password']),level,exam_id,role['role_id'])); db.commit(); uid=c.lastrowid
  return jsonify({'token':token_for(uid),'user':user_payload(uid)}),201
 except mysql.connector.IntegrityError: db.rollback(); return error('Email is already registered',409)
 finally: c.close(); db.close()
@app.post('/api/auth/login')
def login():
 d=request.get_json(silent=True) or {}; identifier=d.get('email',d.get('username','')).strip().lower(); password=d.get('password',''); role=d.get('role','STUDENT').upper()
 if not identifier: return error('Enter a valid username',400)
 if not password: return error('Password is required',400)
 if role not in ('STUDENT','TEACHER'): return error('Invalid role',400)
 u=one('SELECT u.user_id,u.password_hash,role.role_name FROM `USER` u JOIN `ROLE` role ON role.role_id=u.role_id WHERE u.email=%s',(identifier,))
 if not u or u['role_name']!=role or not check_password_hash(u['password_hash'],password): return error('Invalid credentials',401)
 return {'token':token_for(u['user_id']),'user':user_payload(u['user_id'])}
@app.post('/api/auth/forgot-password')
def forgot_password():
 d=request.get_json(silent=True) or {}; email=d.get('email','').strip().lower()
 # Always return the same message: an email address must not become an account-enumeration oracle.
 response={'message':'If an account exists for that email, reset instructions have been issued.'}
 u=one('SELECT user_id,password_hash FROM `USER` WHERE email=%s',(email,)) if email else None
 if u:
  token=reset_token_for(u)
  if app.config['RESET_TOKEN_DELIVERY']=='console': print(f'RagaLearn local reset token for {email}: {token}',flush=True)
  # A real deployment sends this token by email. Console delivery is deliberately used locally.
 return response
@app.post('/api/auth/reset-password')
def reset_password():
 d=request.get_json(silent=True) or {}; password=d.get('password',''); token=d.get('token','')
 if len(password)<6: return error('Password must be at least 6 characters')
 try: claims=jwt.decode(token,app.config['SECRET_KEY'],algorithms=['HS256'])
 except Exception: return error('Reset link is invalid or expired',400)
 if claims.get('purpose')!='password_reset': return error('Reset link is invalid or expired',400)
 db=conn(); c=db.cursor(dictionary=True)
 try:
  c.execute('SELECT password_hash FROM `USER` WHERE user_id=%s FOR UPDATE',(int(claims['sub']),)); u=c.fetchone()
  if not u or not hmac.compare_digest(claims.get('fp',''),reset_fingerprint(u['password_hash'])): return error('Reset link is invalid or has already been used',400)
  c.execute('UPDATE `USER` SET password_hash=%s WHERE user_id=%s',(generate_password_hash(password),int(claims['sub']))); db.commit(); return {'message':'Password reset successfully. Please log in.'}
 except Exception as e: db.rollback(); return error(str(e),500)
 finally: c.close(); db.close()
@app.get('/api/auth/me')
@auth
def me(): return user_payload(g.user_id)
def user_payload(uid): return one('SELECT u.user_id,u.name,u.email,u.level,u.exam_id,e.exam_name,u.current_streak,role.role_name role FROM `USER` u JOIN `EXAM` e ON e.exam_id=u.exam_id JOIN `ROLE` role ON role.role_id=u.role_id WHERE u.user_id=%s',(uid,))

@app.get('/api/exams')
def exams(): return jsonify(many('SELECT * FROM `EXAM` ORDER BY display_order'))
@app.get('/api/exams/<int:exam_id>')
def exam(exam_id):
 x=one('SELECT * FROM `EXAM` WHERE exam_id=%s',(exam_id,)); return jsonify(x) if x else error('Exam not found',404)
@app.get('/api/exams/<int:exam_id>/ragas')
def exam_ragas(exam_id): return jsonify(many('SELECT * FROM `RAGA` WHERE exam_id=%s ORDER BY display_order',(exam_id,)))
@app.get('/api/ragas')
@auth
def ragas(): return jsonify(many('SELECT r.*,COALESCE(p.completion_percentage,0) completion_percentage, CASE WHEN r.display_order=1 OR EXISTS(SELECT 1 FROM `QUIZ_ATTEMPT` a JOIN `RAGA` previous_raga ON previous_raga.raga_id=a.raga_id WHERE a.user_id=%s AND previous_raga.exam_id=r.exam_id AND previous_raga.display_order=r.display_order-1) THEN TRUE ELSE FALSE END is_unlocked FROM `RAGA` r LEFT JOIN user_progress_view p ON p.raga_id=r.raga_id AND p.user_id=%s WHERE r.exam_id=(SELECT exam_id FROM `USER` WHERE user_id=%s) ORDER BY r.display_order',(g.user_id,g.user_id,g.user_id)))
@app.get('/api/ragas/<int:raga_id>')
@auth
def raga(raga_id):
 x=one('SELECT * FROM `RAGA` WHERE raga_id=%s',(raga_id,)); return jsonify(x) if x and raga_unlocked(raga_id) else error('Raga is locked until the previous raga quiz is completed',403)
@app.get('/api/ragas/<int:raga_id>/content')
@auth
def content(raga_id):
 if not raga_unlocked(raga_id): return error('This raga is locked until the previous raga quiz is completed',403)
 return jsonify(many('SELECT c.*,r.raga_name,p.read_completed,p.video_completed,p.completed_at FROM `RAGA_CONTENT` c JOIN `RAGA` r ON r.raga_id=c.raga_id LEFT JOIN `USER_CONTENT_PROGRESS` p ON p.content_id=c.content_id AND p.user_id=%s WHERE c.raga_id=%s AND c.is_mandatory=1 ORDER BY c.display_order',(g.user_id,raga_id)))
@app.get('/api/ragas/<int:raga_id>/progress')
@auth
def progress(raga_id):
 if not raga_unlocked(raga_id): return error('Raga is locked',403)
 return jsonify(one('SELECT * FROM user_progress_view WHERE user_id=%s AND raga_id=%s',(g.user_id,raga_id)))
@app.post('/api/content/<int:content_id>/complete')
@auth
def complete(content_id):
 db=conn(); c=db.cursor(dictionary=True)
 try:
  c.execute('SELECT c.*,r.exam_id FROM `RAGA_CONTENT` c JOIN `RAGA` r ON r.raga_id=c.raga_id JOIN `USER` u ON u.exam_id=r.exam_id WHERE c.content_id=%s AND u.user_id=%s',(content_id,g.user_id)); item=c.fetchone()
  if not item: return error('Content not found',404)
  if not item['is_mandatory']: return error('This legacy section is not part of the current learning path',400)
  c.execute('SELECT c.content_id FROM `RAGA_CONTENT` c LEFT JOIN `USER_CONTENT_PROGRESS` p ON p.content_id=c.content_id AND p.user_id=%s WHERE c.raga_id=%s AND c.is_mandatory=1 AND c.display_order < %s AND p.completed_at IS NULL',(g.user_id,item['raga_id'],item['display_order']))
  if c.fetchone(): return error('Complete the previous mandatory section first',403)
  c.execute('SELECT progress_id FROM `USER_CONTENT_PROGRESS` WHERE user_id=%s AND content_id=%s',(g.user_id,content_id)); new=not bool(c.fetchone())
  c.execute('INSERT INTO `USER_CONTENT_PROGRESS`(user_id,content_id,read_completed,video_completed,completed_at) VALUES(%s,%s,1,1,NOW()) ON DUPLICATE KEY UPDATE read_completed=1,video_completed=1,completed_at=COALESCE(completed_at,NOW())',(g.user_id,content_id))
  if new: c.execute('INSERT INTO `POINTS_TRANSACTION`(user_id,points,source_type,source_id,description) VALUES(%s,1,"LESSON",%s,"Completed learning section")',(g.user_id,content_id))
  activity(db,g.user_id); db.commit(); return {'message':'Section completed','points_earned':1 if new else 0}
 except Exception as e: db.rollback(); return error(str(e),500)
 finally: c.close(); db.close()

@app.get('/api/ragas/<int:raga_id>/quiz')
@auth
def quiz(raga_id):
 if not raga_unlocked(raga_id): return error('Raga is locked',403)
 if not complete_required(raga_id): return error('Complete all mandatory sections to unlock this quiz',403)
 qs=many('SELECT q.question_id,q.question_text,q.difficulty_level FROM `QUESTION` q WHERE q.raga_id=%s AND NOT EXISTS (SELECT 1 FROM `OPTION` o WHERE o.question_id=q.question_id AND o.option_text LIKE "Incorrect option %%") ORDER BY RAND() LIMIT 10',(raga_id,))
 if len(qs)<10: return error('This raga does not yet have 10 complete sourced questions',503)
 for q in qs: q['options']=many('SELECT option_id,option_text FROM `OPTION` WHERE question_id=%s ORDER BY RAND()',(q['question_id'],))
 return jsonify({'raga_id':raga_id,'questions':qs})
@app.post('/api/ragas/<int:raga_id>/quiz/submit')
@auth
def submit_quiz(raga_id):
 d=request.get_json(silent=True) or {}; answers=d.get('answers',[])
 if not raga_unlocked(raga_id): return error('Raga is locked',403)
 if not complete_required(raga_id): return error('Quiz locked',403)
 if len(answers)!=10 or len({a.get('question_id') for a in answers})!=10: return error('Exactly 10 distinct answers are required')
 db=conn(); c=db.cursor(dictionary=True)
 try:
  ids=[a.get('question_id') for a in answers]; marks=','.join(['%s']*10); c.execute(f'SELECT q.question_id FROM `QUESTION` q WHERE q.raga_id=%s AND q.question_id IN ({marks}) AND NOT EXISTS (SELECT 1 FROM `OPTION` o WHERE o.question_id=q.question_id AND o.option_text LIKE "Incorrect option %%")',[raga_id,*ids])
  if len(c.fetchall())!=10: return error('Invalid quiz questions',400)
  c.execute('SELECT COALESCE(MAX(attempt_number),0)+1 n FROM `QUIZ_ATTEMPT` WHERE user_id=%s AND raga_id=%s',(g.user_id,raga_id)); num=c.fetchone()['n']; score=0; evaluated=[]
  for a in answers:
   c.execute('SELECT is_correct FROM `OPTION` WHERE option_id=%s AND question_id=%s',(a.get('selected_option_id'),a.get('question_id'))); opt=c.fetchone()
   if not opt: return error('Invalid selected option',400)
   correct=bool(opt['is_correct']); score+=correct; evaluated.append((a['question_id'],a['selected_option_id'],correct))
  points=score*2; c.execute('INSERT INTO `QUIZ_ATTEMPT`(user_id,raga_id,attempt_number,score,points_earned) VALUES(%s,%s,%s,%s,%s)',(g.user_id,raga_id,num,score,points)); aid=c.lastrowid
  c.executemany('INSERT INTO `USER_ANSWER`(attempt_id,question_id,selected_option_id,is_correct) VALUES(%s,%s,%s,%s)',[(aid,*x) for x in evaluated]); c.execute('INSERT INTO `POINTS_TRANSACTION`(user_id,points,source_type,source_id,description) VALUES(%s,%s,"QUIZ",%s,"Quiz score reward")',(g.user_id,points,aid)); activity(db,g.user_id); db.commit(); return attempt_detail(aid)
 except Exception as e: db.rollback(); return error(str(e),500)
 finally: c.close(); db.close()
@app.get('/api/ragas/<int:raga_id>/attempts')
@auth
def attempts(raga_id): return jsonify(many('SELECT * FROM `QUIZ_ATTEMPT` WHERE user_id=%s AND raga_id=%s ORDER BY attempt_number',(g.user_id,raga_id)))
@app.get('/api/attempts/<int:attempt_id>')
@auth
def attempt(attempt_id):
 x=one('SELECT attempt_id FROM `QUIZ_ATTEMPT` WHERE attempt_id=%s AND user_id=%s',(attempt_id,g.user_id)); return jsonify(attempt_detail(attempt_id)) if x else error('Attempt not found',404)
def attempt_detail(aid):
 a=one('SELECT a.*,r.raga_name FROM `QUIZ_ATTEMPT` a JOIN `RAGA` r ON r.raga_id=a.raga_id WHERE a.attempt_id=%s',(aid,)); a['percentage']=round(a['score']*100/a['total_questions'])
 a['answers']=many('SELECT q.question_text,ua.is_correct,so.option_text selected_option,co.option_text correct_option FROM `USER_ANSWER` ua JOIN `QUESTION` q ON q.question_id=ua.question_id JOIN `OPTION` so ON so.option_id=ua.selected_option_id JOIN `OPTION` co ON co.question_id=q.question_id AND co.is_correct=1 WHERE ua.attempt_id=%s ORDER BY ua.answer_id',(aid,)); return a

@app.get('/api/dashboard')
@app.get('/api/dashboard/stats')
@auth
def dashboard():
 u=user_payload(g.user_id); stats=one('SELECT COALESCE(SUM(points),0) total_points FROM `POINTS_TRANSACTION` WHERE user_id=%s',(g.user_id,)); accuracy=one('SELECT ROUND(AVG(score/total_questions*100),1) accuracy,COUNT(*) quiz_count FROM `QUIZ_ATTEMPT` WHERE user_id=%s',(g.user_id,)); progress=many('SELECT * FROM user_progress_view WHERE user_id=%s ORDER BY raga_id',(g.user_id,));
 for item in progress: item['quiz_completed']=bool(one('SELECT attempt_id FROM `QUIZ_ATTEMPT` WHERE user_id=%s AND raga_id=%s LIMIT 1',(g.user_id,item['raga_id'])))
 complete=bool(progress) and all(item['completion_percentage']==100 and item['quiz_completed'] for item in progress); current=one('SELECT display_order FROM `EXAM` WHERE exam_id=%s',(u['exam_id'],)); upcoming=one('SELECT exam_id,exam_name FROM `EXAM` WHERE display_order=%s',(current['display_order']+1,)) if complete else None
 rank=one('SELECT exam_rank FROM user_leaderboard_view WHERE user_id=%s',(g.user_id,)); return {'user':u,'total_points':stats['total_points'],'quiz_accuracy':accuracy['accuracy'] or 0,'quiz_count':accuracy['quiz_count'],'ragas_completed':sum(x['completion_percentage']==100 and x['quiz_completed'] for x in progress),'rank':rank['exam_rank'] if rank else 1,'progress':progress,'next_exam':upcoming,'score_history':many('SELECT attempted_on,score,total_questions FROM `QUIZ_ATTEMPT` WHERE user_id=%s ORDER BY attempted_on',(g.user_id,))}
@app.get('/api/dashboard/activity-calendar')
@auth
def activity_calendar():
 data=many("SELECT DATE_FORMAT(earned_at,'%%Y-%%m-%%d') date,COUNT(*) activity_count,COALESCE(SUM(ABS(points)),0) points FROM `POINTS_TRANSACTION` WHERE user_id=%s AND earned_at>=DATE_SUB(CURDATE(),INTERVAL 12 MONTH) GROUP BY DATE_FORMAT(earned_at,'%%Y-%%m-%%d') ORDER BY date",(g.user_id,))
 dates=[datetime.date.fromisoformat(row['date']) for row in data]; maximum=run=0; previous=None
 for day in dates:
  run=run+1 if previous and day==previous+datetime.timedelta(days=1) else 1; maximum=max(maximum,run); previous=day
 return {'activity':data,'total_active_days':len(dates),'max_streak':maximum,'range':'current'}
@app.post('/api/exams/next')
@auth
def next_exam():
 db=conn(); c=db.cursor(dictionary=True)
 try:
  c.execute('SELECT exam_id FROM `USER` WHERE user_id=%s FOR UPDATE',(g.user_id,)); user=c.fetchone()
  c.execute('SELECT display_order FROM `EXAM` WHERE exam_id=%s',(user['exam_id'],)); current=c.fetchone()
  c.execute('SELECT COUNT(*) total,COALESCE(SUM(EXISTS(SELECT 1 FROM `QUIZ_ATTEMPT` a WHERE a.user_id=%s AND a.raga_id=r.raga_id) AND NOT EXISTS(SELECT 1 FROM `RAGA_CONTENT` rc LEFT JOIN `USER_CONTENT_PROGRESS` p ON p.content_id=rc.content_id AND p.user_id=%s WHERE rc.raga_id=r.raga_id AND rc.is_mandatory=1 AND p.completed_at IS NULL)),0) completed FROM `RAGA` r WHERE r.exam_id=%s',(g.user_id,g.user_id,user['exam_id'])); status=c.fetchone()
  if not status['total'] or status['completed']!=status['total']: return error('Complete every raga lesson and quiz in this exam first',403)
  c.execute('SELECT exam_id,exam_name FROM `EXAM` WHERE display_order=%s',(current['display_order']+1,)); upcoming=c.fetchone()
  if not upcoming: return error('You have completed the final exam',409)
  c.execute('UPDATE `USER` SET exam_id=%s WHERE user_id=%s',(upcoming['exam_id'],g.user_id)); db.commit(); return {'message':'Advanced to next exam','exam':upcoming}
 except Exception as e: db.rollback(); return error(str(e),500)
 finally: c.close(); db.close()
def exam_history(user_id):
 current=one('SELECT exam_id FROM `USER` WHERE user_id=%s',(user_id,))['exam_id']
 exams=many('SELECT exam_id,exam_name,display_order FROM `EXAM` ORDER BY display_order')
 for exam in exams:
  status=one('SELECT COUNT(*) total,COALESCE(SUM(EXISTS(SELECT 1 FROM `QUIZ_ATTEMPT` a WHERE a.user_id=%s AND a.raga_id=r.raga_id) AND NOT EXISTS(SELECT 1 FROM `RAGA_CONTENT` rc LEFT JOIN `USER_CONTENT_PROGRESS` p ON p.content_id=rc.content_id AND p.user_id=%s WHERE rc.raga_id=r.raga_id AND rc.is_mandatory=1 AND p.completed_at IS NULL)),0) completed FROM `RAGA` r WHERE r.exam_id=%s',(user_id,user_id,exam['exam_id']))
  exam['completed_ragas']=int(status['completed'] or 0); exam['total_ragas']=status['total']
  exam['status']='CURRENT' if exam['exam_id']==current else ('COMPLETED' if status['total'] and status['completed']==status['total'] else ('LOCKED' if exam['display_order']>one('SELECT display_order FROM `EXAM` WHERE exam_id=%s',(current,))['display_order'] else 'PREVIOUS'))
 return exams
@app.get('/api/profile')
@auth
def profile():
 data=dashboard(); data['exam_history']=exam_history(g.user_id); return data
@app.put('/api/profile')
@auth
def update_profile():
 d=request.get_json(silent=True) or {}; name=str(d.get('name','')).strip(); email=str(d.get('email','')).strip().lower(); level=str(d.get('level','')).strip(); exam_id=d.get('exam_id')
 if not name or not email or not level or not exam_id:return error('Name, email, level and current exam are required')
 if not one('SELECT exam_id FROM `EXAM` WHERE exam_id=%s',(exam_id,)):return error('Exam not found',404)
 db=conn(); c=db.cursor()
 try:
  c.execute('UPDATE `USER` SET name=%s,email=%s,level=%s,exam_id=%s WHERE user_id=%s',(name,email,level,exam_id,g.user_id)); db.commit()
  return {'message':'Profile updated successfully','user':user_payload(g.user_id)}
 except mysql.connector.IntegrityError:
  db.rollback(); return error('Email is already registered',409)
 finally:c.close();db.close()
@app.get('/api/profile/activity')
@auth
def profile_activity(): return jsonify(many('SELECT DATE(earned_at) date,SUM(points) points FROM `POINTS_TRANSACTION` WHERE user_id=%s GROUP BY DATE(earned_at) ORDER BY date',(g.user_id,)))
@app.get('/api/leaderboard')
@auth
def leaderboard(): return jsonify(many('SELECT * FROM user_leaderboard_view WHERE exam_id=(SELECT exam_id FROM `USER` WHERE user_id=%s) ORDER BY exam_rank,user_name',(g.user_id,)))
@app.get('/api/leaderboard/<int:exam_id>')
@auth
def leaderboard_exam(exam_id): return jsonify(many('SELECT * FROM user_leaderboard_view WHERE exam_id=%s ORDER BY exam_rank,user_name',(exam_id,)))
@app.get('/api/daily-challenge')
@auth
def daily():
 q=one('SELECT q.question_id,q.question_text,r.raga_name FROM `QUESTION` q JOIN `RAGA` r ON r.raga_id=q.raga_id JOIN `USER` u ON u.exam_id=r.exam_id WHERE q.is_daily_challenge=1 AND u.user_id=%s AND NOT EXISTS (SELECT 1 FROM `OPTION` o WHERE o.question_id=q.question_id AND o.option_text LIKE "Incorrect option %%") ORDER BY q.question_id LIMIT 1',(g.user_id,))
 if not q:return error('No daily challenge available',404)
 q['options']=many('SELECT option_id,option_text FROM `OPTION` WHERE question_id=%s',(q['question_id'],)); q['already_completed']=bool(one('SELECT points_id FROM `POINTS_TRANSACTION` WHERE user_id=%s AND source_type="DAILY_CHALLENGE" AND source_id=%s',(g.user_id,q['question_id']))); return q
@app.post('/api/daily-challenge/submit')
@auth
def daily_submit():
 d=request.get_json(silent=True) or {}; qid=d.get('question_id'); oid=d.get('selected_option_id'); db=conn(); c=db.cursor(dictionary=True)
 try:
  c.execute('SELECT q.question_id FROM `QUESTION` q JOIN `RAGA` r ON r.raga_id=q.raga_id JOIN `USER` u ON u.exam_id=r.exam_id WHERE q.question_id=%s AND q.is_daily_challenge=1 AND u.user_id=%s AND NOT EXISTS (SELECT 1 FROM `OPTION` o WHERE o.question_id=q.question_id AND o.option_text LIKE "Incorrect option %%")',(qid,g.user_id))
  if not c.fetchone(): return error('Invalid daily challenge',400)
  c.execute('SELECT points_id FROM `POINTS_TRANSACTION` WHERE user_id=%s AND source_type="DAILY_CHALLENGE" AND source_id=%s FOR UPDATE',(g.user_id,qid))
  if c.fetchone(): return error('Daily challenge already rewarded',409)
  c.execute('SELECT is_correct FROM `OPTION` WHERE option_id=%s AND question_id=%s',(oid,qid)); o=c.fetchone()
  if not o:return error('Invalid option',400)
  earned=20 if o['is_correct'] else 0
  c.execute('INSERT INTO `POINTS_TRANSACTION`(user_id,points,source_type,source_id,description) VALUES(%s,%s,"DAILY_CHALLENGE",%s,"Daily challenge")',(g.user_id,earned,qid)); activity(db,g.user_id); db.commit(); return {'correct':bool(o['is_correct']),'points_earned':earned}
 except Exception as e: db.rollback(); return error(str(e),500)
 finally: c.close(); db.close()

# Teacher APIs: all curriculum and question data stays in the existing normalized tables.
@app.get('/api/teacher/dashboard')
@auth
@teacher_required
def teacher_dashboard():
 exam_id=request.args.get('exam_id',type=int); params=() if not exam_id else (exam_id,)
 clause='' if not exam_id else ' WHERE exam_id=%s'
 students=many('SELECT * FROM teacher_student_progress_view'+clause,params)
 return {'total_students':len(students),'active_students':sum(s['quiz_attempts']>0 or s['total_points']>0 for s in students),'average_performance':round(sum(float(s['exam_completion_percentage'] or 0) for s in students)/len(students),2) if students else 0,'average_quiz_score':round(sum(float(s['quiz_accuracy'] or 0) for s in students)/len(students),2) if students else 0,'total_quiz_attempts':sum(s['quiz_attempts'] for s in students),'students':students,'exam_statistics':many('SELECT exam_id,exam_name,COUNT(*) students,ROUND(AVG(exam_completion_percentage),2) completion FROM teacher_student_progress_view GROUP BY exam_id,exam_name')}
@app.get('/api/teacher/students')
@auth
@teacher_required
def teacher_students():
 search=request.args.get('search','').strip(); exam_id=request.args.get('exam_id',type=int); sql='SELECT * FROM teacher_student_progress_view WHERE 1=1'; args=[]
 if exam_id: sql+=' AND exam_id=%s'; args.append(exam_id)
 if search: sql+=' AND (name LIKE %s OR email LIKE %s)'; args.extend([f'%{search}%',f'%{search}%'])
 return jsonify(many(sql+' ORDER BY name',tuple(args)))
@app.get('/api/teacher/students/<int:student_id>')
@auth
@teacher_required
def teacher_student(student_id):
 student=one('SELECT * FROM teacher_student_progress_view WHERE user_id=%s',(student_id,))
 if not student:return error('Student not found',404)
 student['raga_progress']=many('SELECT * FROM user_progress_view WHERE user_id=%s ORDER BY raga_id',(student_id,))
 student['attempts']=many('SELECT a.*,r.raga_name FROM `QUIZ_ATTEMPT` a JOIN `RAGA` r ON r.raga_id=a.raga_id WHERE a.user_id=%s ORDER BY attempted_on DESC',(student_id,))
 student['answers']=one('SELECT SUM(is_correct) correct_answers,COUNT(*) total_answers FROM `USER_ANSWER` ua JOIN `QUIZ_ATTEMPT` a ON a.attempt_id=ua.attempt_id WHERE a.user_id=%s',(student_id,)); return student
@app.get('/api/teacher/ragas')
@auth
@teacher_required
def teacher_ragas(): return jsonify(many('SELECT r.*,e.exam_name FROM `RAGA` r JOIN `EXAM` e ON e.exam_id=r.exam_id ORDER BY e.display_order,r.display_order'))
@app.post('/api/teacher/ragas')
@auth
@teacher_required
def teacher_add_raga():
 d=request.get_json(silent=True) or {}; required=['exam_id','raga_name','display_order']
 if any(not d.get(x) for x in required):return error('Exam, raga name and display order are required')
 db=conn(); c=db.cursor(dictionary=True)
 try:
  c.execute('INSERT INTO `RAGA`(exam_id,raga_name,description,display_order) VALUES(%s,%s,%s,%s)',(d['exam_id'],d['raga_name'].strip(),d.get('description',''),d['display_order'])); rid=c.lastrowid; audit(c,'RAGA',rid,'CREATE',new=d);db.commit();return {'raga_id':rid},201
 except mysql.connector.Error as e:db.rollback();return error(str(e),409)
 finally:c.close();db.close()
@app.put('/api/teacher/ragas/<int:raga_id>')
@auth
@teacher_required
def teacher_edit_raga(raga_id):
 d=request.get_json(silent=True) or {}; old=one('SELECT * FROM `RAGA` WHERE raga_id=%s',(raga_id,))
 if not old:return error('Raga not found',404)
 db=conn();c=db.cursor();c.execute('UPDATE `RAGA` SET raga_name=%s,description=%s,display_order=%s WHERE raga_id=%s',(d.get('raga_name',old['raga_name']),d.get('description',old['description']),d.get('display_order',old['display_order']),raga_id));audit(c,'RAGA',raga_id,'UPDATE',old,d);db.commit();c.close();db.close();return {'message':'Raga updated'}
@app.delete('/api/teacher/ragas/<int:raga_id>')
@auth
@teacher_required
def teacher_delete_raga(raga_id):
 old=one('SELECT * FROM `RAGA` WHERE raga_id=%s',(raga_id,));
 if not old:return error('Raga not found',404)
 db=conn();c=db.cursor();audit(c,'RAGA',raga_id,'DELETE',old);c.execute('DELETE FROM `RAGA` WHERE raga_id=%s',(raga_id,));db.commit();c.close();db.close();return {'message':'Raga deleted'}
@app.get('/api/teacher/content')
@auth
@teacher_required
def teacher_content(): return jsonify(many('SELECT c.*,r.raga_name,e.exam_name FROM `RAGA_CONTENT` c JOIN `RAGA` r ON r.raga_id=c.raga_id JOIN `EXAM` e ON e.exam_id=r.exam_id ORDER BY e.display_order,r.display_order,c.display_order'))
@app.post('/api/teacher/content')
@auth
@teacher_required
def teacher_add_content():
 d=request.get_json(silent=True) or {}; required=['raga_id','topic_type','content_text','display_order']
 if any(not d.get(x) for x in required):return error('Raga, topic, content and display order are required')
 db=conn();c=db.cursor();c.execute('INSERT INTO `RAGA_CONTENT`(raga_id,topic_type,content_text,youtube_url,is_mandatory,display_order) VALUES(%s,%s,%s,%s,%s,%s)',(d['raga_id'],d['topic_type'],d['content_text'],d.get('youtube_url'),bool(d.get('is_mandatory',True)),d['display_order']));cid=c.lastrowid;audit(c,'RAGA_CONTENT',cid,'CREATE',new=d);db.commit();c.close();db.close();return {'content_id':cid},201
@app.put('/api/teacher/content/<int:content_id>')
@auth
@teacher_required
def teacher_edit_content(content_id):
 d=request.get_json(silent=True) or {};old=one('SELECT * FROM `RAGA_CONTENT` WHERE content_id=%s',(content_id,))
 if not old:return error('Content not found',404)
 db=conn();c=db.cursor();c.execute('UPDATE `RAGA_CONTENT` SET topic_type=%s,content_text=%s,youtube_url=%s,is_mandatory=%s,display_order=%s WHERE content_id=%s',(d.get('topic_type',old['topic_type']),d.get('content_text',old['content_text']),d.get('youtube_url',old['youtube_url']),d.get('is_mandatory',old['is_mandatory']),d.get('display_order',old['display_order']),content_id));audit(c,'RAGA_CONTENT',content_id,'UPDATE',old,d);db.commit();c.close();db.close();return {'message':'Content updated'}
@app.delete('/api/teacher/content/<int:content_id>')
@auth
@teacher_required
def teacher_delete_content(content_id):
 old=one('SELECT * FROM `RAGA_CONTENT` WHERE content_id=%s',(content_id,));
 if not old:return error('Content not found',404)
 db=conn();c=db.cursor();audit(c,'RAGA_CONTENT',content_id,'DELETE',old);c.execute('DELETE FROM `RAGA_CONTENT` WHERE content_id=%s',(content_id,));db.commit();c.close();db.close();return {'message':'Content deleted'}
@app.get('/api/teacher/questions')
@auth
@teacher_required
def teacher_questions():
 qs=many('SELECT q.*,r.raga_name,e.exam_name FROM `QUESTION` q JOIN `RAGA` r ON r.raga_id=q.raga_id JOIN `EXAM` e ON e.exam_id=r.exam_id ORDER BY e.display_order,r.display_order,q.question_id')
 for q in qs:q['options']=many('SELECT * FROM `OPTION` WHERE question_id=%s ORDER BY option_id',(q['question_id'],))
 return jsonify(qs)
def valid_options(options): return isinstance(options,list) and len(options)==4 and sum(bool(x.get('is_correct')) for x in options)==1 and all(x.get('option_text','').strip() for x in options)
@app.post('/api/teacher/questions')
@auth
@teacher_required
def teacher_add_question():
 d=request.get_json(silent=True) or {}; options=d.get('options',[])
 if not d.get('raga_id') or not d.get('question_text','').strip() or not valid_options(options):return error('A question requires a raga, text, and exactly four options with one correct answer')
 db=conn();c=db.cursor()
 try:
  c.execute('INSERT INTO `QUESTION`(raga_id,question_text,question_type,difficulty_level,is_daily_challenge) VALUES(%s,%s,"MCQ",%s,%s)',(d['raga_id'],d['question_text'].strip(),d.get('difficulty_level','Medium'),bool(d.get('is_daily_challenge',False))));qid=c.lastrowid;c.executemany('INSERT INTO `OPTION`(question_id,option_text,is_correct) VALUES(%s,%s,%s)',[(qid,x['option_text'].strip(),bool(x['is_correct'])) for x in options]);audit(c,'QUESTION',qid,'CREATE',new=d);db.commit();return {'question_id':qid},201
 except Exception as e:db.rollback();return error(str(e),400)
 finally:c.close();db.close()
@app.put('/api/teacher/questions/<int:question_id>')
@auth
@teacher_required
def teacher_edit_question(question_id):
 d=request.get_json(silent=True) or {};old=one('SELECT * FROM `QUESTION` WHERE question_id=%s',(question_id,));options=d.get('options')
 if not old:return error('Question not found',404)
 if options is not None and not valid_options(options):return error('Exactly four options with one correct answer are required')
 db=conn();c=db.cursor()
 try:
  c.execute('UPDATE `QUESTION` SET raga_id=%s,question_text=%s,difficulty_level=%s,is_daily_challenge=%s WHERE question_id=%s',(d.get('raga_id',old['raga_id']),d.get('question_text',old['question_text']),d.get('difficulty_level',old['difficulty_level']),d.get('is_daily_challenge',old['is_daily_challenge']),question_id))
  if options is not None:c.execute('DELETE FROM `OPTION` WHERE question_id=%s',(question_id,));c.executemany('INSERT INTO `OPTION`(question_id,option_text,is_correct) VALUES(%s,%s,%s)',[(question_id,x['option_text'].strip(),bool(x['is_correct'])) for x in options])
  audit(c,'QUESTION',question_id,'UPDATE',old,d);db.commit();return {'message':'Question updated'}
 except Exception as e:db.rollback();return error(str(e),400)
 finally:c.close();db.close()
@app.delete('/api/teacher/questions/<int:question_id>')
@auth
@teacher_required
def teacher_delete_question(question_id):
 old=one('SELECT * FROM `QUESTION` WHERE question_id=%s',(question_id,));
 if not old:return error('Question not found',404)
 db=conn();c=db.cursor();audit(c,'QUESTION',question_id,'DELETE',old);c.execute('DELETE FROM `QUESTION` WHERE question_id=%s',(question_id,));db.commit();c.close();db.close();return {'message':'Question deleted'}
@app.post('/api/teacher/questions/<int:question_id>/options')
@auth
@teacher_required
def teacher_add_option(question_id):
 d=request.get_json(silent=True) or {}
 if not d.get('option_text','').strip():return error('Option text is required')
 db=conn();c=db.cursor(dictionary=True)
 try:
  c.execute('SELECT COUNT(*) n FROM `OPTION` WHERE question_id=%s FOR UPDATE',(question_id,))
  if c.fetchone()['n']>=4:return error('A question can have exactly four options',409)
  c.execute('INSERT INTO `OPTION`(question_id,option_text,is_correct) VALUES(%s,%s,%s)',(question_id,d['option_text'].strip(),bool(d.get('is_correct',False))));oid=c.lastrowid;audit(c,'OPTION',oid,'CREATE',new=d);db.commit();return {'option_id':oid},201
 except Exception as e:db.rollback();return error(str(e),400)
 finally:c.close();db.close()
@app.put('/api/teacher/options/<int:option_id>')
@auth
@teacher_required
def teacher_edit_option(option_id):
 d=request.get_json(silent=True) or {};old=one('SELECT * FROM `OPTION` WHERE option_id=%s',(option_id,))
 if not old:return error('Option not found',404)
 db=conn();c=db.cursor();c.execute('UPDATE `OPTION` SET option_text=%s,is_correct=%s WHERE option_id=%s',(d.get('option_text',old['option_text']),bool(d.get('is_correct',old['is_correct'])),option_id));audit(c,'OPTION',option_id,'UPDATE',old,d);db.commit();c.close();db.close();return {'message':'Option updated'}
@app.delete('/api/teacher/options/<int:option_id>')
@auth
@teacher_required
def teacher_delete_option(option_id):
 old=one('SELECT * FROM `OPTION` WHERE option_id=%s',(option_id,))
 if not old:return error('Option not found',404)
 count=one('SELECT COUNT(*) n FROM `OPTION` WHERE question_id=%s',(old['question_id'],))['n']
 if count<=4:return error('Keep four options; edit the option instead',409)
 db=conn();c=db.cursor();audit(c,'OPTION',option_id,'DELETE',old);c.execute('DELETE FROM `OPTION` WHERE option_id=%s',(option_id,));db.commit();c.close();db.close();return {'message':'Option deleted'}
@app.errorhandler(404)
def notfound(e): return error('Endpoint not found',404)
if __name__=='__main__': app.run(debug=True,port=5000)
