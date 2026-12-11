# MedTrack - Module 1: Access and Approval Control

## Run (Windows, VS Code terminal)
    python -m venv .venv
    .venv\Scripts\activate
    pip install -r requirements.txt
    python init_admin.py
    streamlit run app.py
If activation is blocked: `Set-ExecutionPolicy -Scope Process RemoteSigned`

## Test (expected: 3 passed)
    python -m pytest -q

## How it works
- database/models.py: tables for users, roles, permissions, departments, approvals, audit log
- authentication/permissions.py: RBAC. Allowed = active AND role has permission AND department matches
- authentication/login.py: bcrypt password hashing and user creation
- authentication/approvals.py: request and decide; no self-approval, one decision only
- app.py: screens only. Permission checks live in the service functions

## Demo
1. Log in as admin. Create a Pharmacist and a Pharmacy Manager, both in ICU.
2. Log in as the pharmacist and submit a disposal request.
3. Log in as the manager and approve or reject it. Check the Audit Log.

## GitHub (create an empty repository first)
    git init
    git add .
    git commit -m "Module 1: authentication and approvals"
    git branch -M main
    git remote add origin https://github.com/YOUR_USERNAME/medtrack.git
    git push -u origin main
