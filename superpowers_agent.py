"""
superpowers_agent.py — Telegram-based Autonomous Coding Agent
Now connected directly to a Telegram Bot so you can control your PC from your phone!
"""

import os
import subprocess
import time
import asyncio
from dotenv import load_dotenv
from google import genai
from google.genai import types
from telegram import Update
from telegram.ext import ApplicationBuilder, MessageHandler, filters, ContextTypes

# =====================================================================
# 🛠️ 1. تعريف الأدوات (Tools)
# =====================================================================

def execute_terminal_command(command: str) -> str:
    """Executes a shell command on your local PC and returns the output."""
    print(f"\n[⚙️ AGENT EXECUTING]: {command}")
    try:
        result = subprocess.run(command, shell=True, capture_output=True, text=True, timeout=120)
        output = f"STDOUT:\n{result.stdout}\nSTDERR:\n{result.stderr}"
        return output
    except Exception as e:
        return f"Error executing command: {str(e)}"

def read_file(filepath: str) -> str:
    """Reads the content of a file from your local PC."""
    print(f"\n[📄 AGENT READING]: {filepath}")
    try:
        if not os.path.exists(filepath):
            return f"Error: File '{filepath}' does not exist."
        with open(filepath, 'r', encoding='utf-8') as f:
            return f.read()
    except Exception as e:
        return f"Error reading file: {str(e)}"

def write_file(filepath: str, content: str) -> str:
    """Writes code or text to a file on your local PC."""
    print(f"\n[💾 AGENT WRITING]: {filepath}")
    try:
        os.makedirs(os.path.dirname(os.path.abspath(filepath)), exist_ok=True)
        with open(filepath, 'w', encoding='utf-8') as f:
            f.write(content)
        return f"Success: Wrote {len(content)} characters to {filepath}"
    except Exception as e:
        return f"Error writing file: {str(e)}"

AGENT_TOOLS = [execute_terminal_command, read_file, write_file]

# =====================================================================
# 🧠 2. تعريف المهارات (Skills)
# =====================================================================

SUPERPOWER_SKILL = """
You are an autonomous AI Software Engineer operating on the user's computer, communicating via Telegram.
You have access to tools to interact with the user's computer:
1. `read_file`: Read existing code.
2. `write_file`: Create or modify code files.
3. `execute_terminal_command`: Run tests, install packages, or execute scripts.

## Methodology:
1. **Explain:** Briefly tell the user what you are going to do.
2. **Execute:** Use `write_file` to create code and `execute_terminal_command` to test it.
3. **Debug:** If a command returns an error in STDERR, use your tools to fix it and try again.
4. **Completion:** When you have fully completed the user's request, simply respond with a final message summarizing what you did, and DO NOT call any more tools.
Keep your conversational messages concise as they are being sent via Telegram.
"""

# =====================================================================
# 🤖 3. عقل الوكيل المتزامن مع تليجرام (Async Agent Loop)
# =====================================================================

class AsyncSuperpowerAgent:
    def __init__(self, api_key: str):
        self.client = genai.Client(api_key=api_key)
        self.model_name = "gemini-2.0-flash-lite"

    async def work_on_task(self, task: str, send_msg_func):
        await send_msg_func(f"🎯 [NEW TASK RECEIVED]:\n{task}\n\n🧠 Thinking...")
        
        chat = self.client.aio.chats.create(
            model=self.model_name,
            config=types.GenerateContentConfig(
                system_instruction=SUPERPOWER_SKILL,
                tools=AGENT_TOOLS,
                temperature=0.2,
            )
        )

        try:
            response = await chat.send_message(task)
            
            loop_count = 0
            max_loops = 10 # حماية إضافية لمنع الحلقات اللانهائية
            
            while loop_count < max_loops:
                loop_count += 1
                
                # إرسال أفكار الوكيل للمستخدم عبر التليجرام
                if response.text:
                    await send_msg_func(f"🤖 [AGENT]:\n{response.text}")

                # تنفيذ الأدوات محلياً إذا طلب الوكيل ذلك
                if response.function_calls:
                    for function_call in response.function_calls:
                        tool_name = function_call.name
                        tool_args = function_call.args
                        
                        tool_result = ""
                        if tool_name == "execute_terminal_command":
                            cmd = tool_args.get("command", "")
                            await send_msg_func(f"⚙️ Executing Command: `{cmd}`")
                            tool_result = await asyncio.to_thread(execute_terminal_command, cmd)
                        elif tool_name == "read_file":
                            path = tool_args.get("filepath", "")
                            await send_msg_func(f"📄 Reading File: `{path}`")
                            tool_result = await asyncio.to_thread(read_file, path)
                        elif tool_name == "write_file":
                            path = tool_args.get("filepath", "")
                            await send_msg_func(f"💾 Writing to File: `{path}`")
                            tool_result = await asyncio.to_thread(write_file, path, tool_args.get("content", ""))
                        else:
                            tool_result = f"Error: Tool {tool_name} not found."

                        print("⏳ Waiting 5 seconds to respect Gemini API rate limits...")
                        await asyncio.sleep(5)
                        
                        # إرجاع نتيجة التنفيذ للوكيل لكي يكمل تفكيره
                        response = await chat.send_message(
                            types.Part.from_function_response(
                                name=tool_name,
                                response={"result": tool_result}
                            )
                        )
                else:
                    # إذا لم يطلب الوكيل أي أدوات، فهذا يعني أنه أنهى المهمة
                    await send_msg_func("✅ Task Finished! Ready for the next command.")
                    break
                    
            if loop_count >= max_loops:
                await send_msg_func("⚠️ Agent stopped to prevent infinite loops. Please check the results and give a new command if needed.")
                
        except Exception as e:
            error_msg = str(e)
            if "429" in error_msg:
                await send_msg_func("❌ Error: API Quota Exceeded (429). You have reached the free tier limit. Please check your API key.")
            else:
                await send_msg_func(f"❌ Error during execution: {error_msg}")

# =====================================================================
# 📱 4. ربط الوكيل بالتليجرام
# =====================================================================

async def handle_telegram_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_input = update.message.text
    chat_id = update.message.chat_id
    
    # دالة لإرسال الرسائل الطويلة للتليجرام وتفادي خطأ الحد الأقصى (4096 حرف)
    async def send_to_telegram(text: str):
        max_len = 4000
        for i in range(0, len(text), max_len):
            await context.bot.send_message(chat_id=chat_id, text=text[i:i+max_len])

    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    agent = AsyncSuperpowerAgent(api_key=api_key)
    
    # تشغيل الوكيل وتمرير دالة التليجرام ليرسل النتائج لك مباشرة
    await agent.work_on_task(user_input, send_to_telegram)

if __name__ == "__main__":
    load_dotenv()
    
    GEMINI_KEY = os.environ.get("GEMINI_API_KEY", "").strip()
    TELEGRAM_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    
    if not GEMINI_KEY:
        print("❌ Error: GEMINI_API_KEY is missing in .env")
        exit(1)
    if not TELEGRAM_TOKEN:
        print("❌ Error: TELEGRAM_BOT_TOKEN is missing in .env")
        exit(1)

    print("\n" + "="*50)
    print("🚀 Telegram Agent is Booting up...")
    print("✅ System Ready! Open your Telegram app and send a message to your bot.")
    print("="*50)

    # تشغيل بوت التليجرام ليبدأ الاستماع لرسائلك
    app = ApplicationBuilder().token(TELEGRAM_TOKEN).build()
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_telegram_message))
    
    app.run_polling(allowed_updates=Update.ALL_TYPES)