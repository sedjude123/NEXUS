"""PROJECT NEXUS — Created by Pragadeesh."""
import os

try:
    import mysql.connector
except ImportError:
    mysql = None

DB_CONFIG = {
    'host': os.getenv('NEXUS_DB_HOST', 'localhost'),
    'port': os.getenv('NEXUS_DB_PORT', '3306'),
    'user': os.getenv('NEXUS_DB_USER', 'root'),
    'password': os.getenv('GODSEYE_DB_PASSWORD', ''),
    'database': os.getenv('NEXUS_DB_NAME', 'godseye_db'),
    'connection_timeout': 3
}


def get_connection():
    if mysql is None or os.getenv('GODSEYE_NO_DB') == '1':
        return None
    try:
        return mysql.connector.connect(**DB_CONFIG)
    except mysql.connector.Error as error:
        print('MySQL unavailable:', error)
        return None


def run_sql(query, values=(), read=False):
    """Run one SQL statement, always closing the connection afterwards."""
    connection = get_connection()
    if connection is None:
        return None
    try:
        cursor = connection.cursor()
        cursor.execute(query, values)
        if read:
            return cursor.fetchone()
        connection.commit()
        return True
    except mysql.connector.Error as error:
        print('MySQL error:', error)
        return None
    finally:
        connection.close()


def create_table():
    query = ('CREATE TABLE IF NOT EXISTS activity_log ('
             'id INT AUTO_INCREMENT PRIMARY KEY, action VARCHAR(100), '
             'details TEXT, created_at DATETIME DEFAULT CURRENT_TIMESTAMP)')
    return bool(run_sql(query))


def insert_log(action, details):
    query = 'INSERT INTO activity_log (action, details) VALUES (%s, %s)'
    return bool(run_sql(query, (action, details)))


def get_stats():
    row = run_sql('SELECT COUNT(*) FROM activity_log', read=True)
    if row is None:
        return {'total_logs': None, 'status': 'offline'}
    return {'total_logs': row[0], 'status': 'online'}

TRACKING_TABLES = [
    '''CREATE TABLE IF NOT EXISTS aircraft (
        icao VARCHAR(6) PRIMARY KEY, callsign VARCHAR(20), country VARCHAR(100),
        airline VARCHAR(100), model VARCHAR(100), origin VARCHAR(100), destination VARCHAR(100),
        last_updated DATETIME)''',
    '''CREATE TABLE IF NOT EXISTS ships (
        mmsi VARCHAR(9) PRIMARY KEY, name VARCHAR(180), ship_type VARCHAR(50), flag_country VARCHAR(80),
        departure_port VARCHAR(100), destination VARCHAR(180), last_updated DATETIME)''',
    '''CREATE TABLE IF NOT EXISTS satellites (
        norad_id VARCHAR(8) PRIMARY KEY, name VARCHAR(180), satellite_type VARCHAR(80),
        launch_date DATE, orbit_class VARCHAR(50), inclination DOUBLE, operational_status VARCHAR(80),
        last_updated DATETIME)''',
    '''CREATE TABLE IF NOT EXISTS aircraft_positions (
        id BIGINT AUTO_INCREMENT PRIMARY KEY, icao VARCHAR(6) NOT NULL, recorded_at DATETIME NOT NULL,
        latitude DOUBLE NOT NULL, longitude DOUBLE NOT NULL, altitude_m DOUBLE, speed_ms DOUBLE,
        heading DOUBLE, flight_status VARCHAR(30), source VARCHAR(120),
        UNIQUE KEY unique_aircraft_time (icao, recorded_at), INDEX (recorded_at))''',
    '''CREATE TABLE IF NOT EXISTS ship_positions (
        id BIGINT AUTO_INCREMENT PRIMARY KEY, mmsi VARCHAR(9) NOT NULL, recorded_at DATETIME NOT NULL,
        latitude DOUBLE NOT NULL, longitude DOUBLE NOT NULL, speed_knots DOUBLE, heading DOUBLE,
        time_kind VARCHAR(30), source VARCHAR(120),
        UNIQUE KEY unique_ship_time (mmsi, recorded_at), INDEX (recorded_at))''',
    '''CREATE TABLE IF NOT EXISTS satellite_positions (
        id BIGINT AUTO_INCREMENT PRIMARY KEY, norad_id VARCHAR(8) NOT NULL, recorded_at DATETIME NOT NULL,
        latitude DOUBLE NOT NULL, longitude DOUBLE NOT NULL, altitude_km DOUBLE,
        source VARCHAR(120), UNIQUE KEY unique_satellite_time (norad_id, recorded_at), INDEX (recorded_at))''',
    '''CREATE TABLE IF NOT EXISTS ports (
        port_id VARCHAR(30) PRIMARY KEY, name VARCHAR(180), country VARCHAR(80),
        latitude DOUBLE, longitude DOUBLE, source VARCHAR(120))''',
    '''CREATE TABLE IF NOT EXISTS airports (
        airport_id VARCHAR(12) PRIMARY KEY, name VARCHAR(180), country VARCHAR(80),
        latitude DOUBLE, longitude DOUBLE, source VARCHAR(120))''',
    '''CREATE TABLE IF NOT EXISTS tracking_events (
        id BIGINT AUTO_INCREMENT PRIMARY KEY, object_type VARCHAR(20), object_id VARCHAR(20),
        event_type VARCHAR(80), event_time DATETIME, place VARCHAR(180), source VARCHAR(120),
        INDEX (object_type, object_id, event_time))'''
]


def setup_tracking():
    connection = get_connection()
    if connection is None:
        return False
    cursor = None
    try:
        cursor = connection.cursor()
        for query in TRACKING_TABLES:
            cursor.execute(query)
        connection.commit()
        return True
    except mysql.connector.Error as error:
        print('Tracking database setup error:', error)
        connection.rollback()
        return False
    finally:
        if cursor is not None:
            cursor.close()
        connection.close()


# Created by Pragadeesh.
def save_positions(kind, records):
    """Save validated samples from one batch, using SQL placeholders."""
    from datetime import datetime, timezone
    import math
    import re

    definitions = {
        'aircraft': ('icao', r'[A-Fa-f0-9]{6}', 'aircraft', 'aircraft_positions'),
        'ship': ('mmsi', r'[0-9]{9}', 'ships', 'ship_positions'),
        'satellite': ('norad_id', r'[0-9]{1,8}', 'satellites', 'satellite_positions')
    }
    if kind not in definitions or not isinstance(records, list) or len(records) > 300:
        raise ValueError('Invalid tracking batch')
    id_field, pattern, table, position_table = definitions[kind]
    connection = get_connection()
    if connection is None:
        return None
    cursor = None
    saved = 0
    try:
        cursor = connection.cursor()
        now = datetime.now(timezone.utc)
        for record in records:
            if not isinstance(record, dict):
                continue
            identity = str(record.get('id', '')).strip()
            if not re.fullmatch(pattern, identity):
                continue
            try:
                lat = float(record.get('lat'))
                lon = float(record.get('lon'))
                stamp = float(record.get('time'))
                if not (math.isfinite(lat) and math.isfinite(lon) and math.isfinite(stamp)):
                    continue
                if not (-90 <= lat <= 90 and -180 <= lon <= 180):
                    continue
                if stamp > now.timestamp() + 300 or stamp < now.timestamp() - 86400:
                    continue
                recorded = datetime.fromtimestamp(stamp, timezone.utc).replace(tzinfo=None, microsecond=0)
            except (ValueError, TypeError, OverflowError, OSError):
                continue
            def number(key):
                try:
                    value = float(record.get(key))
                    return value if math.isfinite(value) and abs(value) < 100000000 else None
                except (ValueError, TypeError):
                    return None
            def text(key, limit):
                value = record.get(key)
                return (str(value).strip()[:limit] or None) if value is not None else None
            source = text('source', 120)
            if kind == 'aircraft':
                cursor.execute('''INSERT INTO aircraft (icao, callsign, country, last_updated)
                    VALUES (%s,%s,%s,%s) ON DUPLICATE KEY UPDATE
                    callsign=COALESCE(VALUES(callsign),callsign), country=COALESCE(VALUES(country),country),
                    last_updated=GREATEST(COALESCE(last_updated,VALUES(last_updated)),VALUES(last_updated))''',
                    (identity.upper(), text('callsign',20), text('country',100), recorded))
                cursor.execute('''INSERT IGNORE INTO aircraft_positions
                    (icao,recorded_at,latitude,longitude,altitude_m,speed_ms,heading,flight_status,source)
                    VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)''',
                    (identity.upper(),recorded,lat,lon,number('altitude'),number('speed'),number('heading'),text('status',30),source))
            elif kind == 'ship':
                cursor.execute('''INSERT INTO ships (mmsi,name,ship_type,flag_country,destination,last_updated)
                    VALUES (%s,%s,%s,%s,%s,%s) ON DUPLICATE KEY UPDATE
                    name=COALESCE(VALUES(name),name), ship_type=COALESCE(VALUES(ship_type),ship_type),
                    flag_country=COALESCE(VALUES(flag_country),flag_country), destination=COALESCE(VALUES(destination),destination),
                    last_updated=GREATEST(COALESCE(last_updated,VALUES(last_updated)),VALUES(last_updated))''',
                    (identity,text('name',180),text('type',50),text('flag',80),text('destination',180),recorded))
                cursor.execute('''INSERT IGNORE INTO ship_positions
                    (mmsi,recorded_at,latitude,longitude,speed_knots,heading,time_kind,source)
                    VALUES (%s,%s,%s,%s,%s,%s,%s,%s)''',
                    (identity,recorded,lat,lon,number('speed'),number('heading'),text('time_kind',30),source))
            else:
                cursor.execute('''INSERT INTO satellites (norad_id,name,inclination,last_updated)
                    VALUES (%s,%s,%s,%s) ON DUPLICATE KEY UPDATE name=COALESCE(VALUES(name),name),
                    inclination=COALESCE(VALUES(inclination),inclination),
                    last_updated=GREATEST(COALESCE(last_updated,VALUES(last_updated)),VALUES(last_updated))''',
                    (identity,text('name',180),number('inclination'),recorded))
                cursor.execute('''INSERT IGNORE INTO satellite_positions
                    (norad_id,recorded_at,latitude,longitude,altitude_km,source)
                    VALUES (%s,%s,%s,%s,%s,%s)''',
                    (identity,recorded,lat,lon,number('altitude'),source))
            saved += max(cursor.rowcount, 0)
        connection.commit()
        return saved
    except mysql.connector.Error as error:
        print('Tracking save error:', error)
        connection.rollback()
        return None
    finally:
        if cursor is not None:
            cursor.close()
        connection.close()


def tracking_stats():
    connection = get_connection()
    if connection is None:
        return None
    cursor = None
    try:
        cursor = connection.cursor()
        result = {}
        for name in ['aircraft', 'ships', 'satellites', 'aircraft_positions', 'ship_positions', 'satellite_positions']:
            cursor.execute('SELECT COUNT(*) FROM ' + name)
            result[name] = cursor.fetchone()[0]
        cursor.execute('''SELECT MAX(last_time) FROM (
            SELECT MAX(recorded_at) AS last_time FROM aircraft_positions
            UNION ALL SELECT MAX(recorded_at) FROM ship_positions
            UNION ALL SELECT MAX(recorded_at) FROM satellite_positions) AS samples''')
        last = cursor.fetchone()[0]
        result['last_updated_utc'] = last.isoformat() + 'Z' if last else None
        cursor.execute('''SELECT DATE(recorded_at), COUNT(*) FROM aircraft_positions
            WHERE recorded_at >= UTC_TIMESTAMP() - INTERVAL 7 DAY GROUP BY DATE(recorded_at) ORDER BY DATE(recorded_at)''')
        result['daily_aircraft_samples'] = [[str(row[0]), row[1]] for row in cursor.fetchall()]
        cursor.execute('''SELECT country, COUNT(*) FROM aircraft WHERE country IS NOT NULL AND country <> ''
            GROUP BY country ORDER BY COUNT(*) DESC LIMIT 10''')
        result['aircraft_by_reported_country'] = [[row[0], row[1]] for row in cursor.fetchall()]
        for kind, table in [('ship', 'ship_positions'), ('satellite', 'satellite_positions')]:
            cursor.execute('SELECT DATE(recorded_at), COUNT(*) FROM ' + table +
                           ' WHERE recorded_at >= UTC_TIMESTAMP() - INTERVAL 7 DAY GROUP BY DATE(recorded_at) ORDER BY DATE(recorded_at)')
            result['daily_' + kind + '_samples'] = [[str(row[0]), row[1]] for row in cursor.fetchall()]
        return result
    except mysql.connector.Error as error:
        print('Tracking statistics error:', error)
        return None
    finally:
        if cursor is not None:
            cursor.close()
        connection.close()


def position_history(kind, identity):
    import re
    tables = {'aircraft': ('aircraft_positions', 'icao', r'[A-Fa-f0-9]{6}'),
              'ship': ('ship_positions', 'mmsi', r'[0-9]{9}'),
              'satellite': ('satellite_positions', 'norad_id', r'[0-9]{1,8}')}
    if kind not in tables or not re.fullmatch(tables[kind][2], identity):
        raise ValueError('Invalid tracking identifier')
    table, column, unused = tables[kind]
    connection = get_connection()
    if connection is None:
        return None
    cursor = None
    try:
        cursor = connection.cursor()
        cursor.execute('SELECT recorded_at, latitude, longitude, source FROM ' + table +
                       ' WHERE ' + column + '=%s ORDER BY recorded_at DESC LIMIT 500', (identity,))
        rows = cursor.fetchall()
        return [{'time':row[0].isoformat()+'Z','lat':row[1],'lon':row[2],'source':row[3]} for row in reversed(rows)]
    except mysql.connector.Error as error:
        print('Tracking history error:', error)
        return None
    finally:
        if cursor is not None:
            cursor.close()
        connection.close()


def delete_old_positions():
    connection = get_connection()
    if connection is None:
        return False
    cursor = None
    try:
        cursor = connection.cursor()
        for table in ['aircraft_positions', 'ship_positions', 'satellite_positions']:
            cursor.execute('DELETE FROM ' + table + ' WHERE recorded_at < UTC_TIMESTAMP() - INTERVAL 90 DAY')
        connection.commit()
        return True
    except mysql.connector.Error as error:
        print('History cleanup error:', error)
        connection.rollback()
        return False
    finally:
        if cursor is not None:
            cursor.close()
        connection.close()


def update_aircraft_metadata(icao, values):
    """Store looked-up aircraft details; routes are only possible schedule hints."""
    import re
    if not re.fullmatch(r'[A-Fa-f0-9]{6}', icao) or not isinstance(values, dict):
        raise ValueError('Invalid aircraft information')
    def value(name):
        item = values.get(name)
        return (str(item).strip()[:100] or None) if item is not None else None
    query = '''INSERT INTO aircraft (icao,airline,model,origin,destination)
        VALUES (%s,%s,%s,%s,%s) ON DUPLICATE KEY UPDATE
        airline=COALESCE(VALUES(airline),airline), model=COALESCE(VALUES(model),model),
        origin=COALESCE(VALUES(origin),origin), destination=COALESCE(VALUES(destination),destination)'''
    return bool(run_sql(query, (icao.upper(),value('airline'),value('model'),value('origin'),value('destination'))))

# Created by Pragadeesh.
