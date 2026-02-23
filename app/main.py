import os
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
import psycopg
from psycopg.rows import dict_row

app = FastAPI()

from pydantic import BaseModel

# Add or rename your class to OrderCreate
class OrderCreate(BaseModel):
    customer_id: int       # (or customer_id, depending on what you used)
    product_id: int
    quantity: int

# Using the hardcoded URL directly to bypass the Docker environment variable issue
DB_URL = os.getenv("DATABASE_URL", "")

def get_conn():
    # psycopg 3 connection
    return psycopg.connect(DB_URL, row_factory=dict_row)

class OrderRequest(BaseModel):
    user_id: int
    product_id: int
    quantity: int

# --- ENDPOINTS ---

@app.get("/products")
def list_products():
    with get_conn() as conn:
        with conn.cursor() as cur:
            # FIXED: Changed c.id to c.category_id to match your database schema
            cur.execute("""
                SELECT p.name, c.name as category_name, p.price, p.stock 
                FROM products p
                JOIN categories c ON p.category_id = c.category_id
            """)
            return cur.fetchall()

@app.post("/orders", status_code=201)
def place_order(order: OrderCreate):
    """Anyone can place an order by providing their customer_id in the JSON body"""
    print("\n--- DEBUG: New unauthenticated request to /orders ---")
    
    try:
        # Extract data safely from the Pydantic model
        customer_id = order.customer_id
        product_id = order.product_id
        quantity = order.quantity
        
        print(f"DEBUG: customer_id={customer_id}, product_id={product_id}, quantity={quantity}")

        with get_conn() as conn:
            with conn.cursor() as cur:
                
                # 1. Check stock and get price
                print("DEBUG: Checking product stock and price.")
                cur.execute("SELECT name, price::float, stock FROM products WHERE product_id = %s", (product_id,))
                product = cur.fetchone()
                
                if not product or product["stock"] < quantity:
                    print("DEBUG: Invalid product or insufficient stock. Raising 400.")
                    raise HTTPException(status_code=400, detail="Invalid product or insufficient stock")

                # 2. Atomic order creation (Orders Table)
                print("DEBUG: Inserting into orders table.")
                cur.execute("INSERT INTO orders (customer_id) VALUES (%s) RETURNING order_id;", (customer_id,))
                order_id = cur.fetchone()["order_id"]
                
                # 3. Insert into Order Items
                print(f"DEBUG: Inserting into order_items with order_id={order_id}.")
                cur.execute("INSERT INTO order_items (order_id, product_id, quantity) VALUES (%s, %s, %s)",
                            (order_id, product_id, quantity))
                
                # 4. Update products stock
                print("DEBUG: Updating product stock.")
                cur.execute("UPDATE products SET stock = stock - %s WHERE product_id = %s", (quantity, product_id))

                # CRITICAL: Commit the transaction
                print("DEBUG: Committing transaction.")
                conn.commit()

                # 5. Return response
                total_price = product["price"] * quantity
                response = {
                    "order_id": order_id,
                    "product_name": product["name"],
                    "total_price": total_price,
                    "message": "Order placed successfully"
                }
                
                print(f"DEBUG: Returning response: {response}\n")
                return response
                
    except Exception as e:
        print("\n!!! DEBUG: AN ERROR OCCURRED !!!")
        print(f"Error Type: {type(e).__name__}")
        print(f"Error Message: {str(e)}")
        traceback.print_exc()
        print("--------------------------------\n")
        raise
@app.get("/statistics/products")
def get_product_stats():
    """Aggregated product data"""
    query = """
        SELECT 
            p.name, 
            SUM(oi.quantity) AS total_units_sold, 
            SUM(oi.quantity * p.price)::FLOAT AS turnover
        FROM order_items oi 
        INNER JOIN products p ON oi.product_id = p.product_id
        GROUP BY p.name 
        ORDER BY turnover DESC;
    """
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute(query)
        return cur.fetchall()

@app.get("/statistics/users")
def get_user_stats():
    """Aggregated user data"""
    query = """
        SELECT 
            o.customer_id, 
            COUNT(DISTINCT o.order_id) AS total_orders, 
            SUM(oi.quantity * p.price)::FLOAT AS money_spent
        FROM orders o 
        INNER JOIN order_items oi ON o.order_id = oi.order_id 
        INNER JOIN products p ON oi.product_id = p.product_id
        GROUP BY o.customer_id 
        ORDER BY money_spent DESC;
    """
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute(query)
        return cur.fetchall()