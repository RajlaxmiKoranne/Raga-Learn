import os
from dotenv import load_dotenv
load_dotenv()
class Config:
    SECRET_KEY=os.getenv('SECRET_KEY','dev-change-me')
    RESET_TOKEN_DELIVERY=os.getenv('RESET_TOKEN_DELIVERY','console')
    DB_CONFIG={'host':os.getenv('DB_HOST','localhost'),'port':int(os.getenv('DB_PORT','3306')),'user':os.getenv('DB_USER','root'),'password':os.getenv('DB_PASSWORD',''),'database':os.getenv('DB_NAME','ragalearn')}
