from psycopg2.extras import execute_batch,register_uuid
from src.database.connection import general_operation,get_connection
import uuid
from datetime import datetime
from src.utils.logger import log

logger=log()

register_uuid()  # Register the UUID type with psycopg2

def staging_data_to_db(data, table_name):
    conn = general_operation(get_connection)
    cursor = conn.cursor()
    batch_uuid = uuid.uuid4() # Generate a unique UUID for this batch
    batch_data={
            "batch_id": batch_uuid,
            "total_records": len(data),
            "batch_status": "",
            "created_at": datetime.today(),
            "error_message": None
        } 
    
    if data:
        for row in data:
            row['batch_id']=batch_uuid  # Print each row to the console for debugging

        columns = data[0].keys()
        column_name = ",".join(columns)
        placeholders = ", ".join(f"%({column})s" for column in columns)

        insert_query = f"""
        INSERT INTO {table_name} ({column_name}) VALUES ({placeholders})
        """

        try:
            batch_data["batch_status"]='LOADED'
            insert_query_batch = f"""INSERT INTO ingestion_batches 
            (batch_id, total_records, batch_status, created_at, error_message)
            VALUES (%(batch_id)s, %(total_records)s, %(batch_status)s, %(created_at)s, %(error_message)s)"""
            execute_batch(cursor, insert_query, data)
            logger.info("Executed batch")
            print(f"Inserted {len(data)} records into {table_name} successfully.")
            cursor.execute(insert_query_batch, batch_data)
            conn.commit()
        except Exception as e:
            conn.rollback()
            print(f"error occured while updating ingestion_batches:{e}")
            print(f"Error while committing staging records: {e}")
            print(f"Error inserting data into {table_name}: {e}")
            batch_data["batch_status"] = "FAILED"
            batch_data["error_message"] = str(e)
            insert_query_batch = f"""INSERT INTO ingestion_batches (batch_id, total_records, batch_status, created_at, error_message) 
                                    VALUES (%(batch_id)s, %(total_records)s, %(batch_status)s, %(created_at)s, %(error_message)s)"""
            cursor.execute(insert_query_batch,batch_data)
        
    
    conn.commit()
    cursor.close()
    conn.close()
    return batch_uuid  # Return the batch UUID for reference

def validate_staging_data(batch_id):
    conn = general_operation(get_connection)
    cursor = conn.cursor()
    
    invalid_query = """ 
        SELECT * from staging_orders s 
        WHERE s.batch_id = %s and( 
        (s.customer_id is NULL
        OR s.order_id IS NULL
        OR s.unit_price IS NULL
        OR s.order_status IS NULL
        or s.product_name is NULL
        or s.quantity is NULL
        or s.order_date is NULL
        or s.unit_price <= 0
        or s.order_status not in ('PENDING', 'PAID', 'CANCELLED', 'REFUNDED'))
        or 
        NOT EXISTS (
        SELECT 1 
        FROM customers c
        WHERE c.customer_id = s.customer_id
        )
        or EXISTS(
        SELECT 1
        FROM orders o
        WHERE o.order_id = s.order_id
        )
        or s.order_id in (
        SELECT order_id
        from orders o
        group by order_id
        having count(*) > 1)
        or s.order_id in (
        SELECT order_id 
        from staging_orders
        where batch_id = %s
        group by order_id
        having count(*)>1)
        );
    """
    cursor.execute(invalid_query,(batch_id,batch_id))
    rows = cursor.fetchall()
    if rows:
        error_msg = (
            f"batch rejected: Invalid records found"
        )
        print(f"Invalid records for batch_id:{batch_id}")
        cursor.execute("""UPDATE ingestion_batches SET batch_status = 'REJECTED',error_message=%s WHERE batch_id = %s;""",(error_msg,batch_id))
        conn.commit()
        print(error_msg)

    else:
        try:
            cursor.execute("""INSERT INTO orders (
                    order_id,
                    customer_id,
                    product_name,
                    quantity,
                    order_date,
                    unit_price,
                    order_status
                )
                SELECT
                    order_id,
                    customer_id,
                    product_name,
                    quantity,
                    order_date,
                    unit_price,
                    order_status
                FROM staging_orders
                WHERE batch_id = %s
            """, (batch_id,))
            cursor.execute("""UPDATE ingestion_batches SET batch_status='ACCEPTED',error_message=NULL WHERE batch_id = %s""",(batch_id,))
            conn.commit()
        except Exception as e:
            conn.rollback()
            print("error occured while writing records")
            cursor.execute("UPDATE ingestion_batches SET batch_status = 'FAILED',error_message= %s where batch_id = %s",(str(e),batch_id))

    conn.commit()
    cursor.close()
    conn.close()

def process_batch(batch_id):
    conn = general_operation(get_connection)
    cursor = conn.cursor()
    claimed=False
    try:
        cursor.execute("SELECT batch_status from ingestion_batches where batch_id = %s",(batch_id,))
        rows = cursor.fetchone()
        if rows is None:
            raise ValueError(f"batch not found batch_id: {batch_id}")
        
        batch_status = rows[0]
        if batch_status == 'ACCEPTED':
            print('batch already processed')
        elif batch_status == 'PROCESSING':
            print('batch already claimed')
            return
        elif batch_status == 'REJECTED':
            print("batch rejected")
            return
        elif batch_status == 'LOADED':
            cursor.execute("UPDATE ingestion_batches SET batch_status = 'PROCESSING' " \
            "where batch_id = %s and batch_status = 'LOADED' RETURNING batch_id",(batch_id,))
            claimed_batch =cursor.fetchone()
            if claimed_batch:
                conn.commit()
                print("batch claimed")
                claimed=True
            if claimed_batch is None:
                conn.rollback()
                print("batch already claimed or processed")
                return
    except Exception as e:
        conn.rollback()
        raise
    finally:
        cursor.close()
        conn.close()
    
    if claimed:
        validate_staging_data(batch_id)
