import pyodbc
from apps.connection.local_connection import open_connection
import threading
from apps.connection.odbc_config import build_pyodbc_connection_string

#funcion de conexion a la base de datos del nisira

host = '192.168.100.5'
name = 'CMPA2022'
user = 'sa'
password = '@eisac2020'
connection_string = build_pyodbc_connection_string(host, name, user, password, mars=True)

# Clase para manejar conexiones por hilo
class ThreadLocalConnection(threading.local):
    def __init__(self):
        self.connection = None
    
    def _open(self):
        try:
            self.connection = open_connection(connection_string)
        except Exception as e:
            self.connection = None
            print("---> Error al crear conexión:", str(e))
            raise

    def _validate(self):
        """Descarta sesiones ODBC que SQL Server o la VPN ya cerraron."""
        cursor = self.connection.cursor()
        try:
            cursor.execute("SELECT 1")
            cursor.fetchone()
        finally:
            cursor.close()

    def get_connection(self, validate=True):
        if self.connection is not None and validate:
            try:
                self._validate()
            except Exception:
                self.close()
        if self.connection is None:
            self._open()
        return self.connection
    
    def close(self):
        if self.connection is not None:
            try:
                self.connection.close()
            except:
                pass
            self.connection = None

# Crear instancia thread-local
thread_local_connection = ThreadLocalConnection()

class ResilientConnectionProxy:
    """Mantiene la API histórica y reconecta NISIRA antes de cada cursor."""

    def cursor(self, *args, **kwargs):
        return thread_local_connection.get_connection(validate=True).cursor(*args, **kwargs)

    def commit(self):
        return thread_local_connection.get_connection(validate=False).commit()

    def rollback(self):
        return thread_local_connection.get_connection(validate=False).rollback()

    def close(self):
        thread_local_connection.close()

    def __getattr__(self, name):
        return getattr(thread_local_connection.get_connection(validate=True), name)


# Proxy compatible con los módulos existentes; ya no queda fijado en None ni
# conserva indefinidamente una conexión rota después de una caída de VPN.
connection_donluis = ResilientConnectionProxy()

# Función para obtener una conexión para el hilo actual
def get_thread_connection():
    """
    Retorna una conexión exclusiva para el hilo actual.
    Cada hilo tendrá su propia conexión independiente.
    """
    return thread_local_connection.get_connection()

# Función para cerrar la conexión del hilo actual
def close_thread_connection():
    """
    Cierra la conexión del hilo actual.
    Es recomendable llamar a esta función cuando el hilo termina su trabajo.
    """
    thread_local_connection.close()







