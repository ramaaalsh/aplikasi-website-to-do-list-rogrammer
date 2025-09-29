# models.py
from flask_sqlalchemy import SQLAlchemy
from datetime import datetime, timedelta
from werkzeug.security import generate_password_hash, check_password_hash
import pytz

db = SQLAlchemy()

def get_wib_now():
    """Get current time in WIB timezone (UTC+7)"""
    wib_tz = pytz.timezone('Asia/Jakarta')
    return datetime.now(wib_tz).replace(tzinfo=None)

class Programmer(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    nama = db.Column(db.String(100), nullable=False)
    nim = db.Column(db.String(20), unique=True, nullable=False)
    divisi = db.Column(db.String(50), nullable=False)
    kontak = db.Column(db.String(50), nullable=False)
    status = db.Column(db.String(20), default='Aktif')
    role = db.Column(db.String(10), default='user')  # 'admin' atau 'user'
    password_hash = db.Column(db.String(128))
    created_at = db.Column(db.DateTime, default=get_wib_now)
    updated_at = db.Column(db.DateTime, default=get_wib_now, onupdate=get_wib_now)

    def set_password(self, password):
        self.password_hash = generate_password_hash(password, method='pbkdf2:sha256')
        self.updated_at = get_wib_now()

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)

    def __repr__(self):
        return f'<Programmer {self.nama} ({self.nim})>'

class Task(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    programmer_id = db.Column(db.Integer, db.ForeignKey('programmer.id'), nullable=False)
    deskripsi = db.Column(db.Text, nullable=False)
    deadline = db.Column(db.Date, nullable=False)
    status = db.Column(db.String(20), default='Belum Selesai')
    created_at = db.Column(db.DateTime, default=get_wib_now)
    completed_at = db.Column(db.DateTime, nullable=True)
    updated_at = db.Column(db.DateTime, default=get_wib_now, onupdate=get_wib_now)

    # Relationships
    programmer = db.relationship('Programmer', backref='tasks')
    bukti = db.relationship('BuktiTugas', backref='task', uselist=False, cascade='all, delete-orphan')

    def mark_completed(self):
        self.status = 'Selesai'
        self.completed_at = get_wib_now()
        self.updated_at = get_wib_now()

    def get_duration(self):
        if self.completed_at and self.created_at:
            return self.completed_at - self.created_at
        return None

    def __repr__(self):
        return f'<Task {self.id}: {self.deskripsi[:50]}...>'

class Standby(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    programmer_id = db.Column(db.Integer, db.ForeignKey('programmer.id'), nullable=False)
    status_standby = db.Column(db.String(20), default='Tidak Aktif')  # Aktif, Tidak Aktif, Sedang Mengerjakan
    waktu_update = db.Column(db.DateTime, default=get_wib_now)
    created_at = db.Column(db.DateTime, default=get_wib_now)
    last_status_change = db.Column(db.DateTime, default=get_wib_now)
    status_history = db.Column(db.Text, nullable=True)

    # Relationships
    programmer = db.relationship('Programmer', backref=db.backref('standby_records', lazy='dynamic'))

    def update_status(self, new_status):
        """Update status and track history"""
        if self.status_standby != new_status:
            old_status = self.status_standby
            self.status_standby = new_status
            self.waktu_update = get_wib_now()
            self.last_status_change = get_wib_now()
            
            # Update history
            history_entry = f"{self.last_status_change.isoformat()}:{old_status}->{new_status}"
            if self.status_history:
                self.status_history = f"{self.status_history}|{history_entry}"
            else:
                self.status_history = history_entry

    def get_status_duration(self):
        """Get duration since last status change"""
        if self.last_status_change:
            return get_wib_now() - self.last_status_change
        return None

    def __repr__(self):
        return f'<Standby {self.programmer.nama}: {self.status_standby}>'

class BuktiTugas(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    task_id = db.Column(db.Integer, db.ForeignKey('task.id'), nullable=False)
    file_path = db.Column(db.String(255), nullable=False)
    upload_date = db.Column(db.DateTime, default=get_wib_now)
    file_size = db.Column(db.Integer, nullable=True)
    original_filename = db.Column(db.String(255), nullable=True)
    file_type = db.Column(db.String(50), nullable=True)

    def get_file_info(self):
        """Get file information if file exists"""
        import os
        if os.path.exists(self.file_path):
            try:
                stat = os.stat(self.file_path)
                return {
                    'size': stat.st_size,
                    'exists': True,
                    'modified': datetime.fromtimestamp(stat.st_mtime),
                    'size_mb': round(stat.st_size / (1024 * 1024), 2)
                }
            except Exception as e:
                return {'exists': False, 'error': str(e)}
        return {'exists': False}

    def get_filename(self):
        """Extract filename from path"""
        import os
        return os.path.basename(self.file_path) if self.file_path else None

    def __repr__(self):
        return f'<BuktiTugas {self.id}: Task {self.task_id}>'

class SystemLog(db.Model):
    """System logging for audit trail"""
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('programmer.id'), nullable=True)
    action = db.Column(db.String(100), nullable=False)
    description = db.Column(db.Text, nullable=True)
    ip_address = db.Column(db.String(45), nullable=True)
    user_agent = db.Column(db.Text, nullable=True)
    timestamp = db.Column(db.DateTime, default=get_wib_now)

    # Relationships
    user = db.relationship('Programmer', backref='logs')

    @staticmethod
    def log_action(user_id, action, description=None, ip_address=None, user_agent=None):
        """Helper method to create log entries"""
        try:
            log = SystemLog(
                user_id=user_id,
                action=action,
                description=description,
                ip_address=ip_address,
                user_agent=user_agent
            )
            db.session.add(log)
            return log
        except Exception as e:
            print(f"Error creating log: {e}")
            return None

    def __repr__(self):
        return f'<SystemLog {self.id}: {self.action} by User {self.user_id}>'

# Database utility functions
def init_database(app):
    """Initialize database with default data"""
    with app.app_context():
        try:
            # Create all tables
            db.create_all()
            
            # Create default admin if not exists
            admin = Programmer.query.filter_by(nim='admin').first()
            if not admin:
                admin = Programmer(
                    nama='Admin PTA',
                    nim='admin',
                    divisi='Admin',
                    kontak='admin@pta.com',
                    status='Aktif',
                    role='admin'
                )
                admin.set_password('admin123')
                db.session.add(admin)
                db.session.commit()
                print("✓ Default admin created successfully!")
                print("  Login: nim=admin, password=admin123")
            else:
                print("✓ Admin already exists")
            
            print("✓ Database initialized successfully!")
            
        except Exception as e:
            print(f"✗ Error initializing database: {e}")
            db.session.rollback()

def get_stats():
    """Get application statistics"""
    try:
        stats = {
            'total_programmers': Programmer.query.filter_by(role='user').count(),
            'total_admins': Programmer.query.filter_by(role='admin').count(),
            'total_tasks': Task.query.count(),
            'pending_tasks': Task.query.filter_by(status='Belum Selesai').count(),
            'completed_tasks': Task.query.filter_by(status='Selesai').count(),
            'active_standby': Standby.query.filter_by(status_standby='Aktif').count(),
            'working_programmers': Standby.query.filter_by(status_standby='Sedang Mengerjakan').count(),
            'inactive_standby': Standby.query.filter_by(status_standby='Tidak Aktif').count()
        }
        return stats
    except Exception as e:
        print(f"Error getting stats: {e}")
        return None