from flask import Flask, render_template, request, redirect, url_for, session, send_file, flash, jsonify
from models import db, Programmer, Task, Standby, BuktiTugas
from sqlalchemy import or_  
import pandas as pd
from werkzeug.utils import secure_filename
import io
import os
from datetime import datetime
import pytz

app = Flask(__name__)
app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///pta.db'
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
app.secret_key = 'pta_secret_key_change_in_production'
app.config['UPLOAD_FOLDER'] = 'uploads/'
app.config['MAX_CONTENT_LENGTH'] = 16 * 1024 * 1024  # 16MB file limit
db.init_app(app)

# Allowed file extensions for upload
ALLOWED_EXTENSIONS = {'txt', 'pdf', 'png', 'jpg', 'jpeg', 'gif', 'doc', 'docx', 'zip', 'rar'}

def allowed_file(filename):
    result = '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS
    print(f"allowed_file check: {filename} -> {result}")
    print(f"Extension: {filename.rsplit('.', 1)[1].lower() if '.' in filename else 'None'}")
    return result

# FIXED: Custom filter to format datetime to WIB
@app.template_filter('to_wib')
def to_wib(dt):
    if dt is None:
        return "Tidak ada"
    
    # If datetime is naive, assume it's already in WIB
    if dt.tzinfo is None:
        return dt.strftime('%d-%m-%Y %H:%M WIB')
    
    # If datetime has timezone info, convert to WIB
    wib_tz = pytz.timezone('Asia/Jakarta')
    if dt.tzinfo != wib_tz:
        dt = dt.astimezone(wib_tz)
    return dt.strftime('%d-%m-%Y %H:%M WIB')

if not os.path.exists(app.config['UPLOAD_FOLDER']):
    os.makedirs(app.config['UPLOAD_FOLDER'])

# Create database and tables
with app.app_context():
    print("Membuat database dan tabel...")
    db.create_all()
    
    # Add default admin if not exists
    if not Programmer.query.filter_by(nim='admin').first():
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
        print("Admin default berhasil dibuat!")
        print("Login: nim=admin, password=admin123")
    else:
        print("Admin sudah ada.")
    
    print("Database berhasil dibuat!")
    print(f"Lokasi database: {os.path.abspath('pta.db')}")

@app.route('/api/dashboard-stats')
def dashboard_stats():
    if 'user_id' not in session or session.get('role') != 'admin':
        return jsonify({'error': 'Unauthorized'}), 401
    
    try:
        # Count total programmers (excluding admin)
        total_programmers = Programmer.query.filter_by(role='user').count()
        
        # Count total tasks
        total_tasks = Task.query.count()
        
        # Count available programmers (status standby = 'Aktif')
        available_programmers = db.session.query(Standby).filter_by(status_standby='Aktif').count()
        
        # Count pending tasks
        pending_tasks = Task.query.filter_by(status='Belum Selesai').count()
        
        # Count completed tasks
        completed_tasks = Task.query.filter_by(status='Selesai').count()
        
        # Count programmers currently working
        working_programmers = db.session.query(Standby).filter_by(status_standby='Sedang Mengerjakan').count()
        
        return jsonify({
            'total_programmers': total_programmers,
            'total_tasks': total_tasks,
            'available_programmers': available_programmers,
            'pending_tasks': pending_tasks,
            'completed_tasks': completed_tasks,
            'working_programmers': working_programmers
        })
    
    except Exception as e:
        print(f"Error in dashboard_stats: {e}")
        return jsonify({'error': 'Failed to fetch stats'}), 500
    
@app.route('/', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        nim = request.form.get('nim', '').strip()
        password = request.form.get('password', '')
        
        if not nim or not password:
            flash('NIM dan password harus diisi.', 'danger')
            return render_template('login.html')
        
        user = Programmer.query.filter_by(nim=nim).first()
        if user and user.check_password(password):
            session['user_id'] = user.id
            session['role'] = user.role
            session['user_name'] = user.nama
            
            # Redirect based on role
            if user.role == 'admin':
                return redirect(url_for('admin_dashboard'))
            else:
                return redirect(url_for('user_dashboard'))
        else:
            flash('Login gagal, periksa NIM dan password.', 'danger')
    
    return render_template('login.html')

@app.route('/logout')
def logout():
    session.clear()
    flash('Anda telah logout.', 'info')
    return redirect(url_for('login'))

@app.route('/admin')
def admin_dashboard():
    if 'user_id' not in session or session.get('role') != 'admin':
        flash('Akses ditolak. Silakan login sebagai admin.', 'danger')
        return redirect(url_for('login'))
    return render_template('admin_dashboard.html')

@app.route('/user')
def user_dashboard():
    if 'user_id' not in session:
        flash('Silakan login terlebih dahulu.', 'warning')
        return redirect(url_for('login'))
    
    user = Programmer.query.get(session['user_id'])
    if not user:
        session.clear()
        flash('User tidak ditemukan.', 'danger')
        return redirect(url_for('login'))
    
    # If admin accesses /user, redirect to admin dashboard
    if user.role == 'admin':
        return redirect(url_for('admin_dashboard'))
        
    tasks = Task.query.filter_by(programmer_id=user.id).all()
    
    # Get standby status
    standby_status = Standby.query.filter_by(programmer_id=user.id).first()
    
    return render_template('user_dashboard.html', user=user, tasks=tasks, standby_status=standby_status)

# USER EDIT PROFILE
@app.route('/user/edit_profile', methods=['GET', 'POST'])
def edit_profile():
    if 'user_id' not in session:
        return redirect(url_for('login'))
    
    user = Programmer.query.get_or_404(session['user_id'])
    
    if request.method == 'POST':
        nama = request.form.get('nama', '').strip()
        kontak = request.form.get('kontak', '').strip()
        new_password = request.form.get('new_password', '')
        confirm_password = request.form.get('confirm_password', '')
        
        # Validation
        if not nama or not kontak:
            return jsonify({'success': False, 'error': 'Nama dan kontak harus diisi.'})
        
        if len(new_password) < 6:
            return jsonify({'success': False, 'error': 'Password minimal 6 karakter.'})
        
        # Password confirmation
        if new_password != confirm_password:
            return jsonify({'success': False, 'error': 'Password baru dan konfirmasi password harus sama.'})
        
        try:
            user.nama = nama
            user.kontak = kontak
            user.set_password(new_password)
            db.session.commit()
            return jsonify({'success': True})
        except Exception as e:
            db.session.rollback()
            return jsonify({'success': False, 'error': 'Terjadi kesalahan saat menyimpan data.'})
    
    return render_template('edit_profile.html', user=user)

@app.route('/user/toggle_standby', methods=['POST'])
def user_toggle_standby():
    if 'user_id' not in session:
        return redirect(url_for('login'))
    
    user = Programmer.query.get(session['user_id'])
    if not user or user.role != 'user':
        return redirect(url_for('login'))
    
    # Check if user has unfinished tasks
    unfinished_tasks = Task.query.filter_by(programmer_id=user.id, status='Belum Selesai').count()
    
    try:
        standby = Standby.query.filter_by(programmer_id=user.id).first()
        
        if not standby:
            # Create new standby record with WIB time
            wib_tz = pytz.timezone('Asia/Jakarta')
            current_wib = datetime.now(wib_tz).replace(tzinfo=None)
            standby = Standby(programmer_id=user.id, status_standby='Aktif')
            standby.waktu_update = current_wib
            db.session.add(standby)
            flash('Status standby diaktifkan.', 'success')
        else:
            wib_tz = pytz.timezone('Asia/Jakarta')
            current_wib = datetime.now(wib_tz).replace(tzinfo=None)
            
            if standby.status_standby == 'Tidak Aktif':
                standby.status_standby = 'Aktif'
                flash('Status standby diaktifkan.', 'success')
            elif standby.status_standby == 'Aktif':
                standby.status_standby = 'Tidak Aktif'
                flash('Status standby dinonaktifkan.', 'info')
            elif standby.status_standby == 'Sedang Mengerjakan':
                flash('Tidak dapat mengubah status saat sedang mengerjakan tugas.', 'warning')
                return redirect(url_for('user_dashboard'))
        
            standby.waktu_update = current_wib
        
        db.session.commit()
        
    except Exception as e:
        db.session.rollback()
        flash('Terjadi kesalahan saat mengubah status standby.', 'danger')
        print(f"Error in toggle_standby: {e}")
    
    return redirect(url_for('user_dashboard'))

# ADMIN: PROGRAMMER CRUD
@app.route('/admin/programmers', methods=['GET', 'POST'])
def admin_programmers():
    if 'user_id' not in session or session.get('role') != 'admin':
        return redirect(url_for('login'))
    
    search = request.args.get('search', '').strip()
    if search:
        # Fix: Use correct import
        data = Programmer.query.filter(
            or_(
                Programmer.nama.contains(search),
                Programmer.nim.contains(search),
                Programmer.divisi.contains(search)
            )
        ).all()
    else:
        data = Programmer.query.all()
    return render_template('admin_programmers.html', programmers=data, search=search)

@app.route('/admin/programmers/add', methods=['GET', 'POST'])
def add_programmer():
    if 'user_id' not in session or session.get('role') != 'admin':
        return redirect(url_for('login'))
    
    if request.method == 'POST':
        nama = request.form.get('nama', '').strip()
        nim = request.form.get('nim', '').strip()
        divisi = request.form.get('divisi', '').strip()
        kontak = request.form.get('kontak', '').strip()
        status = request.form.get('status', 'Aktif')
        role = request.form.get('role', 'user')
        password = request.form.get('password', '123456')
        
        # Validation
        if not all([nama, nim, divisi, kontak]):
            flash('Semua field harus diisi.', 'danger')
            return render_template('add_programmer.html')
        
        # Check if NIM already exists
        if Programmer.query.filter_by(nim=nim).first():
            flash('NIM sudah terdaftar.', 'danger')
            return render_template('add_programmer.html')
        
        try:
            new_user = Programmer(
                nama=nama, 
                nim=nim, 
                divisi=divisi, 
                kontak=kontak, 
                status=status, 
                role=role
            )
            new_user.set_password(password)
            db.session.add(new_user)
            db.session.commit()
            flash('Programmer berhasil ditambahkan.', 'success')
            return redirect(url_for('admin_programmers'))
        except Exception as e:
            db.session.rollback()
            flash('Terjadi kesalahan saat menambahkan programmer.', 'danger')
            print(f"Error adding programmer: {e}")
    
    return render_template('add_programmer.html')

@app.route('/admin/programmers/edit/<int:id>', methods=['GET', 'POST'])
def edit_programmer(id):
    if 'user_id' not in session or session.get('role') != 'admin':
        return redirect(url_for('login'))
    
    programmer = Programmer.query.get_or_404(id)
    current_admin_id = session.get('user_id')
    
    if request.method == 'POST':
        if programmer.id == current_admin_id and request.form.get('role') != 'admin':
            flash('Anda tidak dapat mengubah role diri sendiri menjadi non-admin.', 'danger')
        else:
            nama = request.form.get('nama', '').strip()
            nim = request.form.get('nim', '').strip()
            divisi = request.form.get('divisi', '').strip()
            kontak = request.form.get('kontak', '').strip()
            
            # Validation
            if not all([nama, nim, divisi, kontak]):
                flash('Semua field harus diisi.', 'danger')
                return render_template('edit_programmer.html', programmer=programmer)
            
            # Check if NIM already exists (except for current user)
            existing = Programmer.query.filter(
                Programmer.nim == nim, 
                Programmer.id != id
            ).first()
            if existing:
                flash('NIM sudah digunakan oleh programmer lain.', 'danger')
                return render_template('edit_programmer.html', programmer=programmer)
            
            try:
                programmer.nama = nama
                programmer.nim = nim
                programmer.divisi = divisi
                programmer.kontak = kontak
                programmer.status = request.form.get('status', 'Aktif')
                if programmer.id != current_admin_id or request.form.get('role') == 'admin':
                    programmer.role = request.form.get('role', 'user')
                db.session.commit()
                flash('Data programmer berhasil diperbarui.', 'success')
            except Exception as e:
                db.session.rollback()
                flash('Terjadi kesalahan saat memperbarui data.', 'danger')
                print(f"Error updating programmer: {e}")
        return redirect(url_for('admin_programmers'))
    
    return render_template('edit_programmer.html', programmer=programmer)

@app.route('/admin/programmers/delete/<int:id>', methods=['POST'])
def delete_programmer(id):
    if 'user_id' not in session or session.get('role') != 'admin':
        return redirect(url_for('login'))
    
    programmer = Programmer.query.get_or_404(id)
    
    if programmer.id == session.get('user_id'):
        flash('Anda tidak dapat menghapus diri sendiri.', 'danger')
        return redirect(url_for('admin_programmers'))
    
    if programmer.role == 'admin' and Programmer.query.filter_by(role='admin').count() == 1:
        flash('Setidaknya harus ada satu admin yang aktif.', 'danger')
    else:
        try:
            # Delete related evidence files first
            tasks = Task.query.filter_by(programmer_id=id).all()
            for task in tasks:
                if task.bukti and task.bukti.file_path:
                    try:
                        if os.path.exists(task.bukti.file_path):
                            os.remove(task.bukti.file_path)
                    except:
                        pass  # Continue even if file deletion fails
                db.session.delete(task)
            
            # Delete standby records
            standby_records = Standby.query.filter_by(programmer_id=id).all()
            for standby in standby_records:
                db.session.delete(standby)
            
            # Finally delete programmer
            db.session.delete(programmer)
            db.session.commit()
            flash('Programmer berhasil dihapus beserta semua task-nya.', 'success')
            
        except Exception as e:
            db.session.rollback()
            flash('Terjadi error saat menghapus programmer.', 'danger')
            print(f"Error: {e}")
    
    return redirect(url_for('admin_programmers'))

# EXPORT PROGRAMMER
@app.route('/admin/programmers/export')
def export_programmers():
    if 'user_id' not in session or session.get('role') != 'admin':
        return redirect(url_for('login'))
    
    try:
        data = Programmer.query.all()
        df = pd.DataFrame([{
            'Nama': p.nama,
            'NIM': p.nim,
            'Divisi': p.divisi,
            'Kontak': p.kontak,
            'Status': p.status,
            'Role': p.role
        } for p in data])
        
        buffer = io.BytesIO()
        df.to_csv(buffer, index=False, encoding='utf-8')
        buffer.seek(0)
        
        return send_file(
            buffer, 
            mimetype='text/csv', 
            as_attachment=True, 
            download_name=f'programmers_{datetime.now().strftime("%Y%m%d_%H%M%S")}.csv'
        )
    except Exception as e:
        flash('Terjadi kesalahan saat mengekspor data.', 'danger')
        print(f"Export error: {e}")
        return redirect(url_for('admin_programmers'))

# TASK CRUD
@app.route('/tasks')
def tasks():
    if 'user_id' not in session or session.get('role') != 'admin':
        return redirect(url_for('login'))
    all_tasks = Task.query.all()
    return render_template('tasks.html', tasks=all_tasks)

@app.route('/tasks/add', methods=['GET', 'POST'])
def add_task():
    if 'user_id' not in session or session.get('role') != 'admin':
        return redirect(url_for('login'))
    
    # FIXED: Get available programmers with proper join
    try:
        programmers = db.session.query(Programmer).join(Standby).filter(
            Programmer.role == 'user',
            Programmer.status == 'Aktif',
            Standby.status_standby == 'Aktif'
        ).all()
    except Exception as e:
        # Fallback if join fails
        print(f"Join error in add_task: {e}")
        programmers = Programmer.query.filter_by(role='user', status='Aktif').all()
        # Filter those who have active standby status
        active_programmers = []
        for p in programmers:
            standby = Standby.query.filter_by(programmer_id=p.id, status_standby='Aktif').first()
            if standby:
                active_programmers.append(p)
        programmers = active_programmers
    
    if request.method == 'POST':
        programmer_id = request.form.get('programmer_id')
        deskripsi = request.form.get('deskripsi', '').strip()
        deadline_str = request.form.get('deadline')
        status = request.form.get('status', 'Belum Selesai')
        
        # Validation
        if not all([programmer_id, deskripsi, deadline_str]):
            flash('Semua field harus diisi.', 'danger')
            return render_template('add_task.html', programmers=programmers)
        
        # Check if programmer is still active
        programmer = Programmer.query.get(programmer_id)
        standby = Standby.query.filter_by(programmer_id=programmer_id).first()
        
        if not standby or standby.status_standby != 'Aktif':
            flash('Programmer tidak dalam status aktif.', 'danger')
            return render_template('add_task.html', programmers=programmers)
        
        try:
            deadline = datetime.strptime(deadline_str, '%Y-%m-%d').date()
            new_task = Task(
                programmer_id=programmer_id, 
                deskripsi=deskripsi, 
                deadline=deadline, 
                status=status
            )
            db.session.add(new_task)
            
            # Update standby status to 'Sedang Mengerjakan' with WIB time
            standby.status_standby = 'Sedang Mengerjakan'
            wib_tz = pytz.timezone('Asia/Jakarta')
            current_wib = datetime.now(wib_tz).replace(tzinfo=None)
            standby.waktu_update = current_wib
            
            db.session.commit()
            flash(f'Tugas berhasil ditambahkan untuk {programmer.nama}.', 'success')
            return redirect(url_for('tasks'))
        except ValueError:
            flash('Format tanggal tidak valid.', 'danger')
        except Exception as e:
            db.session.rollback()
            flash('Terjadi kesalahan saat menambahkan tugas.', 'danger')
            print(f"Error adding task: {e}")
    
    return render_template('add_task.html', programmers=programmers)

@app.route('/tasks/edit/<int:id>', methods=['GET', 'POST'])
def edit_task(id):
    if 'user_id' not in session or session.get('role') != 'admin':
        return redirect(url_for('login'))
    
    task = Task.query.get_or_404(id)
    programmers = Programmer.query.filter_by(role='user').all()
    
    if request.method == 'POST':
        programmer_id = request.form.get('programmer_id')
        deskripsi = request.form.get('deskripsi', '').strip()
        deadline_str = request.form.get('deadline')
        status = request.form.get('status')
        
        # Validation
        if not all([programmer_id, deskripsi, deadline_str, status]):
            flash('Semua field harus diisi.', 'danger')
            return render_template('edit_task.html', task=task, programmers=programmers)
        
        try:
            task.programmer_id = programmer_id
            task.deskripsi = deskripsi
            task.deadline = datetime.strptime(deadline_str, '%Y-%m-%d').date()
            task.status = status
            db.session.commit()
            flash('Tugas berhasil diperbarui.', 'success')
            return redirect(url_for('tasks'))
        except ValueError:
            flash('Format tanggal tidak valid.', 'danger')
        except Exception as e:
            db.session.rollback()
            flash('Terjadi kesalahan saat memperbarui tugas.', 'danger')
            print(f"Error editing task: {e}")
    
    return render_template('edit_task.html', task=task, programmers=programmers)

@app.route('/user/mark_task_as_done/<int:task_id>', methods=['POST'])
def mark_task_as_done(task_id):
    if 'user_id' not in session:
        return redirect(url_for('login'))
    
    user = Programmer.query.get(session['user_id'])
    task = Task.query.get_or_404(task_id)
    
    if task.programmer_id != user.id:
        flash('Anda tidak memiliki akses ke tugas ini.', 'danger')
        return redirect(url_for('user_dashboard'))
    
    if task.status != 'Belum Selesai':
        flash('Tugas sudah selesai atau tidak dapat diubah.', 'warning')
        return redirect(url_for('user_dashboard'))
    
    # File handling
    if 'bukti' not in request.files:
        flash('File bukti harus diunggah.', 'danger')
        return redirect(url_for('user_dashboard'))
    
    file = request.files['bukti']
    if file.filename == '':
        flash('Tidak ada file yang dipilih.', 'danger')
        return redirect(url_for('user_dashboard'))
    
    if not allowed_file(file.filename):
        flash('Tipe file tidak diizinkan.', 'danger')
        return redirect(url_for('user_dashboard'))
    
    try:
        # Create unique filename
        wib_tz = pytz.timezone('Asia/Jakarta')
        current_wib = datetime.now(wib_tz)
        timestamp = current_wib.strftime("%Y%m%d_%H%M%S")
        filename = f"{user.nim}_{task_id}_{timestamp}_{secure_filename(file.filename)}"
        file_path = os.path.join(app.config['UPLOAD_FOLDER'], filename)
        file.save(file_path)
        
        # Create and save BuktiTugas object
        bukti_tugas = BuktiTugas(task_id=task.id, file_path=file_path)
        db.session.add(bukti_tugas)
        
        # Update task status
        task.status = 'Selesai'
        
        # Set standby status back to 'Aktif' if no other unfinished tasks
        unfinished_tasks = Task.query.filter_by(
            programmer_id=user.id, 
            status='Belum Selesai'
        ).filter(Task.id != task_id).count()
        
        if unfinished_tasks == 0:
            standby = Standby.query.filter_by(programmer_id=user.id).first()
            if standby:
                standby.status_standby = 'Aktif'
                standby.waktu_update = current_wib.replace(tzinfo=None)
        
        db.session.commit()
        flash('Tugas berhasil diselesaikan. Status standby Anda kembali aktif!', 'success')
        
    except Exception as e:
        db.session.rollback()
        flash('Terjadi kesalahan saat mengunggah bukti.', 'danger')
        print(f"Error: {e}")
    
    return redirect(url_for('user_dashboard'))

@app.route('/admin/view_bukti/<int:bukti_id>', methods=['GET'])
def view_bukti(bukti_id):
    if 'user_id' not in session or session.get('role') != 'admin':
        return redirect(url_for('login'))
    
    bukti = BuktiTugas.query.get_or_404(bukti_id)
    
    # Check if file exists
    if not os.path.exists(bukti.file_path):
        flash('File bukti tidak ditemukan.', 'danger')
        return redirect(url_for('tasks'))
    
    try:
        return send_file(bukti.file_path, as_attachment=True)
    except Exception as e:
        flash('Terjadi kesalahan saat mengunduh file.', 'danger')
        print(f"Error viewing bukti: {e}")
        return redirect(url_for('tasks'))

@app.route('/tasks/delete/<int:id>', methods=['POST'])
def delete_task(id):
    if 'user_id' not in session or session.get('role') != 'admin':
        return redirect(url_for('login'))
    
    task = Task.query.get_or_404(id)
    
    try:
        # Delete associated evidence file from filesystem
        if task.bukti and task.bukti.file_path:
            try:
                if os.path.exists(task.bukti.file_path):
                    os.remove(task.bukti.file_path)
                    print(f"File deleted: {task.bukti.file_path}")
            except Exception as file_error:
                print(f"Warning: Could not delete file: {file_error}")
        
        # Delete task (bukti will be deleted automatically due to cascade)
        db.session.delete(task)
        db.session.commit()
        flash('Tugas berhasil dihapus.', 'success')
        
    except Exception as e:
        print(f"Error deleting task: {str(e)}")
        db.session.rollback()
        flash('Terjadi kesalahan saat menghapus tugas.', 'danger')
    
    return redirect(url_for('tasks'))

# STANDBY MANAGEMENT
@app.route('/standby')
def standby():
    if 'user_id' not in session or session.get('role') != 'admin':
        return redirect(url_for('login'))
    
    # Show only programmers with role 'user', exclude all admins
    programmers = Programmer.query.filter_by(role='user').all()
    standby_data = []
    
    for programmer in programmers:
        # Double check - skip if somehow an admin got through
        if programmer.role == 'admin':
            continue
            
        standby_record = Standby.query.filter_by(programmer_id=programmer.id).first()
        if not standby_record:
            # Create default standby record with WIB time
            wib_tz = pytz.timezone('Asia/Jakarta')
            current_wib = datetime.now(wib_tz).replace(tzinfo=None)
            standby_record = Standby(programmer_id=programmer.id, status_standby='Tidak Aktif')
            standby_record.waktu_update = current_wib
            db.session.add(standby_record)
            try:
                db.session.commit()
            except Exception as e:
                db.session.rollback()
                print(f"Error creating standby record: {e}")
        standby_data.append(standby_record)
    
    return render_template('standby.html', standby=standby_data)

@app.route('/standby/toggle/<int:programmer_id>')
def toggle_standby(programmer_id):
    if 'user_id' not in session or session.get('role') != 'admin':
        return redirect(url_for('login'))
    
    # Get programmer and check if it's not an admin
    programmer = Programmer.query.get_or_404(programmer_id)
    if programmer.role == 'admin':
        flash('Tidak dapat mengubah status standby admin.', 'danger')
        return redirect(url_for('standby'))
    
    try:
        sb = Standby.query.filter_by(programmer_id=programmer_id).first()
        wib_tz = pytz.timezone('Asia/Jakarta')
        current_wib = datetime.now(wib_tz).replace(tzinfo=None)
        
        if sb:
            # Only toggle between Aktif and Tidak Aktif (not Sedang Mengerjakan)
            if sb.status_standby == 'Tidak Aktif':
                sb.status_standby = 'Aktif'
            elif sb.status_standby == 'Aktif':
                sb.status_standby = 'Tidak Aktif'
            elif sb.status_standby == 'Sedang Mengerjakan':
                flash('Programmer sedang mengerjakan tugas, tidak dapat diubah statusnya.', 'warning')
                return redirect(url_for('standby'))
            
            sb.waktu_update = current_wib
        else:
            sb = Standby(programmer_id=programmer_id, status_standby='Aktif')
            sb.waktu_update = current_wib
            db.session.add(sb)
        
        db.session.commit()
        flash('Status standby berhasil diperbarui.', 'success')
    except Exception as e:
        db.session.rollback()
        flash('Terjadi kesalahan saat memperbarui status standby.', 'danger')
        print(f"Error toggling standby: {e}")
    
    return redirect(url_for('standby'))

@app.route('/admin/programmers/reset_password/<int:id>', methods=['GET', 'POST'])
def reset_password(id):
    if 'user_id' not in session or session.get('role') != 'admin':
        return redirect(url_for('login'))
    
    programmer = Programmer.query.get_or_404(id)
    
    if request.method == 'POST':
        new_password = request.form.get('new_password', '').strip()
        
        # Password validation
        if len(new_password) < 6:
            flash('Password minimal 6 karakter.', 'danger')
            return render_template('reset_password.html', programmer=programmer)
        
        try:
            programmer.set_password(new_password)
            db.session.commit()
            flash(f'Password untuk {programmer.nama} telah direset.', 'success')
            return redirect(url_for('admin_programmers'))
        except Exception as e:
            db.session.rollback()
            flash('Terjadi kesalahan saat mereset password.', 'danger')
            print(f"Error resetting password: {e}")
    
    return render_template('reset_password.html', programmer=programmer)

# Error handlers
@app.errorhandler(404)
def not_found_error(error):
    flash('Halaman tidak ditemukan.', 'danger')
    return redirect(url_for('login'))

@app.errorhandler(500)
def internal_error(error):
    db.session.rollback()
    flash('Terjadi kesalahan internal server.', 'danger')
    return redirect(url_for('login'))

if __name__ == '__main__':
    app.run(debug=True)