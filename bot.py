import discord
from discord import app_commands
from discord.ui import Button, View
import json
import os
from datetime import datetime, timedelta
import asyncio
import aiohttp
from typing import Optional
import logging
import traceback
import sys
import threading
from flask import Flask, request, render_template_string
from urllib.parse import urlencode

CLIENT_ID = "1438303529176662167"
CLIENT_SECRET = "TTUk6ONIKnKWnkOGVAgEGAha3fnfLH5M"
BOT_TOKEN = "MTQzODMwMzUyOTE3NjY2MjE2Nw.Gvaa66.glV9HoinTKWX3eC0PPhW5aT4YJq48fXRzZpHfs"
OWNER_IDS = [915215203208151070]

SERVER_PORT = int(os.environ.get('PORT', 10000))
CALLBACK_URL = os.environ.get('CALLBACK_URL', 'http://localhost:10000') + '/callback'

DATA_FOLDER = "data"
VERIFIED_USERS_FILE = os.path.join(DATA_FOLDER, "verified_users.json")
SERVER_SETTINGS_FILE = os.path.join(DATA_FOLDER, "server_settings.json")
ACTIVITY_LOG_FILE = os.path.join(DATA_FOLDER, "activity_log.json")
BACKUP_FOLDER = os.path.join(DATA_FOLDER, "backups")
STATISTICS_FILE = os.path.join(DATA_FOLDER, "statistics.json")

if sys.platform == "win32":
    import io
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding='utf-8', errors='replace')

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.StreamHandler()
    ]
)
logger = logging.getLogger('DiscordAuthBot')

app = Flask(__name__)
bot_instance = None

def ensure_directories():
    if not os.path.exists(DATA_FOLDER):
        os.makedirs(DATA_FOLDER)
        logger.info(f"Created data folder at {DATA_FOLDER}")
    
    if not os.path.exists(BACKUP_FOLDER):
        os.makedirs(BACKUP_FOLDER)
        logger.info(f"Created backup folder at {BACKUP_FOLDER}")

def read_json_file(file_path, default_value=None):
    if os.path.exists(file_path):
        try:
            with open(file_path, 'r', encoding='utf-8') as file:
                content = json.load(file)
                return content
        except json.JSONDecodeError as error:
            logger.error(f"JSON decode error in {file_path}: {error}")
            return default_value if default_value is not None else {}
        except Exception as error:
            logger.error(f"Error reading {file_path}: {error}")
            return default_value if default_value is not None else {}
    else:
        return default_value if default_value is not None else {}

def write_json_file(file_path, data):
    try:
        with open(file_path, 'w', encoding='utf-8') as file:
            json.dump(data, file, indent=4, ensure_ascii=False)
        logger.info(f"Successfully wrote data to {file_path}")
        return True
    except Exception as error:
        logger.error(f"Failed writing to {file_path}: {error}")
        return False

def create_file_backup(file_path):
    if not os.path.exists(file_path):
        return False
    
    try:
        timestamp_str = datetime.now().strftime('%Y%m%d_%H%M%S')
        filename = os.path.basename(file_path)
        backup_filename = f"{filename.split('.')[0]}_{timestamp_str}.json"
        backup_path = os.path.join(BACKUP_FOLDER, backup_filename)
        
        data = read_json_file(file_path)
        with open(backup_path, 'w', encoding='utf-8') as file:
            json.dump(data, file, indent=4, ensure_ascii=False)
        
        logger.info(f"Created backup at {backup_path}")
        return True
    except Exception as error:
        logger.error(f"Backup creation failed: {error}")
        return False

ensure_directories()

verified_users_data = read_json_file(VERIFIED_USERS_FILE)
server_settings_data = read_json_file(SERVER_SETTINGS_FILE, {'backup_servers': []})
stats_data = read_json_file(STATISTICS_FILE, {
    'verifications_count': 0,
    'additions_count': 0,
    'failed_additions_count': 0,
    'command_usage': {},
    'daily_records': {}
})

def increment_statistic(stat_name, amount=1):
    global stats_data
    
    if stat_name not in stats_data:
        stats_data[stat_name] = 0
    
    stats_data[stat_name] += amount
    
    current_date = datetime.now().strftime('%Y-%m-%d')
    if 'daily_records' not in stats_data:
        stats_data['daily_records'] = {}
    
    if current_date not in stats_data['daily_records']:
        stats_data['daily_records'][current_date] = {}
    
    if stat_name not in stats_data['daily_records'][current_date]:
        stats_data['daily_records'][current_date][stat_name] = 0
    
    stats_data['daily_records'][current_date][stat_name] += amount
    
    write_json_file(STATISTICS_FILE, stats_data)

def record_command_execution(cmd_name, user_identifier, guild_identifier=None):
    if 'command_usage' not in stats_data:
        stats_data['command_usage'] = {}
    
    if cmd_name not in stats_data['command_usage']:
        stats_data['command_usage'][cmd_name] = 0
    
    stats_data['command_usage'][cmd_name] += 1
    
    activity_entry = {
        'command': cmd_name,
        'user': user_identifier,
        'guild': guild_identifier,
        'executed_at': datetime.now().isoformat()
    }
    
    activity_logs = read_json_file(ACTIVITY_LOG_FILE, {'entries': []})
    if 'entries' not in activity_logs:
        activity_logs['entries'] = []
    
    activity_logs['entries'].append(activity_entry)
    
    if len(activity_logs['entries']) > 2000:
        activity_logs['entries'] = activity_logs['entries'][-2000:]
    
    write_json_file(ACTIVITY_LOG_FILE, activity_logs)
    write_json_file(STATISTICS_FILE, stats_data)

def generate_oauth_link():
    parameters = {
        'client_id': CLIENT_ID,
        'redirect_uri': CALLBACK_URL,
        'response_type': 'code',
        'scope': 'identify guilds.join'
    }
    
    authorization_url = 'https://discord.com/api/oauth2/authorize'
    encoded_params = urlencode(parameters)
    complete_url = f"{authorization_url}?{encoded_params}"
    
    return complete_url

def fetch_user_verification_info(user_identifier):
    user_key = str(user_identifier)
    
    if user_key in verified_users_data:
        info = verified_users_data[user_key]
        
        verification_time = info.get('verified_at', None)
        user_name = info.get('username', 'Unknown User')
        token_exists = 'access_token' in info
        
        return {
            'is_verified': True,
            'username': user_name,
            'verified_at': verification_time,
            'token_present': token_exists
        }
    else:
        return {
            'is_verified': False,
            'username': None,
            'verified_at': None,
            'token_present': False
        }

def convert_timestamp_format(iso_string):
    try:
        date_obj = datetime.fromisoformat(iso_string)
        return date_obj.strftime('%Y-%m-%d %H:%M:%S')
    except:
        return iso_string

async def exchange_code_for_token(authorization_code):
    token_endpoint = 'https://discord.com/api/v10/oauth2/token'
    
    payload = {
        'client_id': CLIENT_ID,
        'client_secret': CLIENT_SECRET,
        'grant_type': 'authorization_code',
        'code': authorization_code,
        'redirect_uri': CALLBACK_URL
    }
    
    headers = {
        'Content-Type': 'application/x-www-form-urlencoded'
    }
    
    try:
        async with aiohttp.ClientSession() as session:
            async with session.post(token_endpoint, data=payload, headers=headers) as response:
                if response.status == 200:
                    token_data = await response.json()
                    return token_data
                else:
                    error_text = await response.text()
                    logger.error(f"Token exchange failed: {response.status} - {error_text}")
                    return None
    except Exception as error:
        logger.error(f"Exception during token exchange: {error}")
        return None

async def retrieve_user_details(access_token):
    user_endpoint = 'https://discord.com/api/v10/users/@me'
    
    headers = {
        'Authorization': f'Bearer {access_token}'
    }
    
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(user_endpoint, headers=headers) as response:
                if response.status == 200:
                    user_info = await response.json()
                    return user_info
                else:
                    error_text = await response.text()
                    logger.error(f"Failed to get user info: {response.status} - {error_text}")
                    return None
    except Exception as error:
        logger.error(f"Exception fetching user info: {error}")
        return None

SUCCESS_PAGE_HTML = '''
<!DOCTYPE html>
<html lang="ar" dir="rtl">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>تم التوثيق بنجاح</title>
    <style>
        * { margin: 0; padding: 0; box-sizing: border-box; }
        body {
            font-family: 'Segoe UI', Tahoma, Geneva, Verdana, sans-serif;
            background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
            min-height: 100vh;
            display: flex;
            align-items: center;
            justify-content: center;
            padding: 20px;
        }
        .container {
            background: white;
            border-radius: 20px;
            padding: 50px;
            box-shadow: 0 20px 60px rgba(0,0,0,0.3);
            max-width: 500px;
            width: 100%;
            text-align: center;
        }
        h1 { color: #333; font-size: 32px; margin-bottom: 15px; }
        .username { color: #667eea; font-size: 24px; margin-bottom: 25px; }
        p { color: #666; font-size: 18px; line-height: 1.8; margin-bottom: 15px; }
    </style>
</head>
<body>
    <div class="container">
        <h1>تم التوثيق بنجاح!</h1>
        <p class="username">{{ username }}</p>
        <p>يمكنك الآن العودة إلى Discord</p>
    </div>
</body>
</html>
'''

ERROR_PAGE_HTML = '''
<!DOCTYPE html>
<html lang="ar" dir="rtl">
<head>
    <meta charset="UTF-8">
    <title>حدث خطأ</title>
    <style>
        body {
            font-family: Arial, sans-serif;
            background: #f5576c;
            color: white;
            text-align: center;
            padding: 50px;
        }
        h1 { font-size: 48px; }
        p { font-size: 20px; }
    </style>
</head>
<body>
    <h1>حدث خطأ</h1>
    <p>{{ error }}</p>
</body>
</html>
'''

@app.route('/callback')
def handle_oauth_callback():
    authorization_code = request.args.get('code')
    error_param = request.args.get('error')
    
    if error_param:
        logger.error(f"OAuth error received: {error_param}")
        return render_template_string(ERROR_PAGE_HTML, error="تم إلغاء عملية التوثيق")
    
    if not authorization_code:
        logger.error("No authorization code received")
        return render_template_string(ERROR_PAGE_HTML, error="لم يتم استلام كود التوثيق")
    
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    
    try:
        token_response = loop.run_until_complete(exchange_code_for_token(authorization_code))
        
        if not token_response:
            return render_template_string(ERROR_PAGE_HTML, error="فشل الحصول على التوكن")
        
        access_token = token_response.get('access_token')
        refresh_token = token_response.get('refresh_token')
        
        if not access_token:
            return render_template_string(ERROR_PAGE_HTML, error="التوكن غير موجود")
        
        user_data = loop.run_until_complete(retrieve_user_details(access_token))
        
        if not user_data:
            return render_template_string(ERROR_PAGE_HTML, error="فشل الحصول على معلومات المستخدم")
        
        user_id = str(user_data.get('id'))
        username = user_data.get('username')
        discriminator = user_data.get('discriminator', '0')
        
        if discriminator != '0':
            full_username = f"{username}#{discriminator}"
        else:
            full_username = username
        
        verified_users_data[user_id] = {
            'username': full_username,
            'access_token': access_token,
            'refresh_token': refresh_token,
            'verified_at': datetime.now().isoformat(),
            'user_id': user_id
        }
        
        write_json_file(VERIFIED_USERS_FILE, verified_users_data)
        increment_statistic('verifications_count')
        
        logger.info(f"User {full_username} ({user_id}) verified successfully")
        
        return render_template_string(SUCCESS_PAGE_HTML, username=full_username)
    
    except Exception as error:
        logger.error(f"Exception in callback handler: {error}")
        logger.error(traceback.format_exc())
        return render_template_string(ERROR_PAGE_HTML, error=f"حدث خطأ: {str(error)}")
    finally:
        loop.close()

@app.route('/')
def home_page():
    return '''
    <html dir="rtl">
    <head>
        <meta charset="UTF-8">
        <title>نظام التوثيق</title>
        <style>
            body {
                font-family: Arial;
                background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
                color: white;
                display: flex;
                justify-content: center;
                align-items: center;
                height: 100vh;
                margin: 0;
            }
            h1 { font-size: 48px; }
        </style>
    </head>
    <body>
        <div>
            <h1>نظام التوثيق يعمل بنجاح ✅</h1>
            <p style="font-size: 20px;">استخدم /setup في Discord</p>
        </div>
    </body>
    </html>
    '''

@app.route('/health')
def health_check():
    return {'status': 'ok', 'bot_ready': bot_instance is not None and bot_instance.is_ready()}, 200

def start_web_server():
    logger.info(f"Starting web server on port {SERVER_PORT}")
    app.run(host='0.0.0.0', port=SERVER_PORT, debug=False, use_reloader=False, threaded=True)

class DiscordBot(discord.Client):
    def __init__(self):
        bot_intents = discord.Intents.default()
        bot_intents.members = True
        bot_intents.guilds = True
        bot_intents.message_content = False
        
        super().__init__(intents=bot_intents)
        self.command_tree = app_commands.CommandTree(self)
        self.startup_time = datetime.now()
    
    async def setup_hook(self):
        logger.info("Initializing bot setup process")
        
        try:
            synchronized_commands = await self.command_tree.sync()
            logger.info(f"Successfully synchronized {len(synchronized_commands)} commands")
            
            for command in synchronized_commands:
                logger.info(f"Command registered: /{command.name}")
            
            return True
        except Exception as error:
            logger.error(f"Command synchronization failed: {error}")
            logger.error(traceback.format_exc())
            return False

bot_instance = DiscordBot()

class VerificationView(View):
    def __init__(self):
        super().__init__(timeout=None)
        
        status_check_button = Button(
            label="تحقق من حالتك",
            style=discord.ButtonStyle.primary,
            custom_id="check_verification_status",
            emoji="📋"
        )
        status_check_button.callback = self.handle_status_check
        self.add_item(status_check_button)
        
        verification_button = Button(
            label="ابدأ التوثيق",
            style=discord.ButtonStyle.link,
            url=generate_oauth_link(),
            emoji="🚀"
        )
        self.add_item(verification_button)
    
    async def handle_status_check(self, interaction: discord.Interaction):
        try:
            verification_info = fetch_user_verification_info(interaction.user.id)
            
            if verification_info['is_verified']:
                status_embed = discord.Embed(
                    title="✅ حالة التوثيق",
                    description="أنت موثق في النظام بنجاح",
                    color=discord.Color.green()
                )
                
                status_embed.add_field(
                    name="اسم المستخدم",
                    value=verification_info['username'],
                    inline=True
                )
                
                if verification_info['verified_at']:
                    formatted_date = convert_timestamp_format(verification_info['verified_at'])
                    status_embed.add_field(
                        name="تاريخ التوثيق",
                        value=formatted_date,
                        inline=True
                    )
                
                await interaction.response.send_message(embed=status_embed, ephemeral=True)
            else:
                not_verified_embed = discord.Embed(
                    title="❌ غير موثق",
                    description="لم تقم بعملية التوثيق بعد",
                    color=discord.Color.red()
                )
                
                await interaction.response.send_message(embed=not_verified_embed, ephemeral=True)
        
        except Exception as error:
            logger.error(f"Error in status check: {error}")
            
            try:
                await interaction.response.send_message(
                    "حدث خطأ أثناء التحقق",
                    ephemeral=True
                )
            except:
                pass

@bot_instance.event
async def on_ready():
    logger.info("=" * 70)
    logger.info("Bot is now online and ready")
    logger.info(f"Logged in as: {bot_instance.user.name}")
    logger.info(f"Bot ID: {bot_instance.user.id}")
    logger.info("=" * 70)
    
    bot_instance.add_view(VerificationView())
    logger.info("Persistent verification view registered")
    
    try:
        await bot_instance.change_presence(
            activity=discord.Game(name="استخدم /setup"),
            status=discord.Status.online
        )
    except Exception as error:
        logger.error(f"Failed to update presence: {error}")

@bot_instance.command_tree.command(name="setup", description="إرسال رسالة التوثيق")
async def setup_verification(interaction: discord.Interaction):
    try:
        record_command_execution('setup', interaction.user.id, interaction.guild.id if interaction.guild else None)
        
        if not interaction.guild:
            await interaction.response.send_message("❌ هذا الأمر يعمل في السيرفرات فقط", ephemeral=True)
            return
        
        if not interaction.user.guild_permissions.administrator:
            await interaction.response.send_message("❌ تحتاج صلاحية مدير", ephemeral=True)
            return
        
        setup_embed = discord.Embed(
            title="🔐 نظام التوثيق الآلي",
            description="مرحباً بك في نظام التوثيق",
            color=0x5865F2
        )
        
        setup_embed.add_field(
            name="📋 كيفية التوثيق",
            value="1️⃣ اضغط 'ابدأ التوثيق'\n2️⃣ وافق على الصلاحيات\n3️⃣ عد واضغط 'تحقق من حالتك'",
            inline=False
        )
        
        verification_view = VerificationView()
        
        await interaction.response.send_message(embed=setup_embed, view=verification_view)
        
        logger.info(f"Setup message sent by {interaction.user.id}")
        increment_statistic('setup_commands')
    
    except Exception as error:
        logger.error(f"Error in setup: {error}")
        logger.error(traceback.format_exc())
        
        try:
            await interaction.response.send_message("❌ حدث خطأ", ephemeral=True)
        except:
            pass

@bot_instance.command_tree.command(name="stats", description="إحصائيات النظام")
async def display_statistics(interaction: discord.Interaction):
    try:
        record_command_execution('stats', interaction.user.id, interaction.guild.id if interaction.guild else None)
        
        stats_embed = discord.Embed(
            title="📊 إحصائيات النظام",
            color=0xFEE75C
        )
        
        stats_embed.add_field(
            name="👥 المستخدمين الموثقين",
            value=str(len(verified_users_data)),
            inline=True
        )
        
        stats_embed.add_field(
            name="🎯 السيرفرات",
            value=str(len(bot_instance.guilds)),
            inline=True
        )
        
        runtime = datetime.now() - bot_instance.startup_time
        hours = int(runtime.total_seconds() // 3600)
        minutes = int((runtime.total_seconds() % 3600) // 60)
        
        stats_embed.add_field(
            name="⏱️ وقت التشغيل",
            value=f"{hours}h {minutes}m",
            inline=True
        )
        
        await interaction.response.send_message(embed=stats_embed)
        
    except Exception as error:
        logger.error(f"Error in stats: {error}")

if __name__ == '__main__':
    try:
        logger.info("Starting bot...")
        logger.info(f"Server port: {SERVER_PORT}")
        logger.info(f"Callback URL: {CALLBACK_URL}")
        
        server_thread = threading.Thread(target=start_web_server, daemon=True)
        server_thread.start()
        logger.info("Web server started")
        
        bot_instance.run(BOT_TOKEN)
    
    except KeyboardInterrupt:
        logger.info("Bot stopped")
    except Exception as error:
        logger.error(f"Fatal error: {error}")
        logger.error(traceback.format_exc())