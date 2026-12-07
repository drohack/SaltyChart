/** The Python interpreter the backend spawns: `python3` in the Linux image, `python` on Windows. */
export const PYTHON = process.platform === 'win32' ? 'python' : 'python3';
