from pathlib import Path
import psycopg2
import os
from dotenv import load_dotenv
from psycopg2.extras import execute_batch
from src.utils.logger import log
import time

load_dotenv(override=True)


def get_connection():
    """
    Establishes a connection to the PostgreSQL database using psycopg2.

    Returns:
        connection: A psycopg2 connection object.
    """
    try:
        # Replace these values with your actual database credentials
        connection = psycopg2.connect(
            host=os.getenv("host"),
            database=os.getenv("database"),
            user=os.getenv("user"),
            password=os.getenv("password")
        )
        return connection
    except psycopg2.OperationalError:
        raise

def load_data_to_db(data, table_name):
    conn = general_operation(get_connection)
    cursor = conn.cursor()
    logger = log()

    columns = data[0].keys()
    column_name = ",".join(columns)
    placeholders =", ".join(f"%({column})s" for column in columns)

    insert_query = f"""
    INSERT INTO {table_name} ({column_name}) VALUES ({placeholders})
    """
    try:
        execute_batch(cursor, insert_query, data,page_size=100)
        print(f"Inserted {len(data)} records into {table_name} successfully.")
        logger.info(f"Inserted {len(data)} records into {table_name} successfully.")
        conn.commit()
    except Exception as e:
        conn.rollback()
        logger.error(f"Error inserting data into {table_name}: {e}")
        raise
    finally:
        cursor.close()
        conn.close()


def general_operation(operation,retry_attempts=3,*args,**kwargs):
    attempt=0
    while attempt<retry_attempts:
        try:
            result=operation(*args,**kwargs)
            return result
        except Exception as e:
            if not is_retryable_error(e):
                raise
            attempt+=1

            if attempt == retry_attempts:
                raise 

            delay=2**(attempt-1)
            time.sleep(delay)

def is_retryable_error(error)->bool:
    RETRYABLE_ERRORS= {
    "40P01",
    "40001"}

    sql_state = getattr(error, "pgcode", None)
    return sql_state in RETRYABLE_ERRORS