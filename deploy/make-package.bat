@echo off
rem Packs the project for upload to the server: creates kjs-leads.tar.gz in the project folder.
rem Leaves out secrets (.env), local databases, Python/Node installs and test output.
setlocal
cd /d "%~dp0.."
if exist kjs-leads.tar.gz del kjs-leads.tar.gz
tar -czf kjs-leads.tar.gz ^
  --exclude=.env --exclude=*.db --exclude=*.db-wal --exclude=*.db-shm ^
  --exclude=node_modules --exclude=__pycache__ --exclude=.pytest_cache ^
  --exclude=frontend/dist --exclude=frontend/test-results --exclude=frontend/playwright-report ^
  --exclude=tsconfig.tsbuildinfo ^
  .dockerignore README.md LEAD_AGENT_ARCHITECTURE.md agent backend frontend deploy
if errorlevel 1 ( echo Packing failed. & pause & exit /b 1 )
echo.
echo Created: %CD%\kjs-leads.tar.gz
echo Next: upload it to the server (see deploy\DEPLOY.md, step 4).
pause
