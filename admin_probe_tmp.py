import sys, os, traceback
sys.path.insert(0, '.')
sys.path.insert(0, 'tools')
LOG = os.path.join(os.environ.get('TEMP', '.'), 'admin_probe.log')
def log(msg):
    with open(LOG, 'a', encoding='utf-8') as f:
        f.write(str(msg) + '\n')
open(LOG, 'w').close()
try:
    import importlib.util
    spec = importlib.util.spec_from_file_location("admin_console", "tools/admin_console.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    log('module loaded')
    app = m.AdminApp()
    log('app created')
    app.after(12000, app.destroy)
    app.mainloop()
    log('mainloop ended normally')
except Exception:
    log('EXCEPTION:/n' + traceback.format_exc())
print('LOG=', LOG)
