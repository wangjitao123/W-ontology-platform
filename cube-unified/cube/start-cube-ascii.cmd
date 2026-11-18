@echo off
REM ASCII-only launcher (no Chinese comments: cmd reads files as ANSI/GBK and
REM UTF-8 Chinese comments get mangled into garbage commands, see PLAN.md).
cd /d "%~dp0"
set CUBEJS_DEV_MODE=true
call npm run dev
