export function downloadFile(name: string, type: string, content: string): void {
  const url = URL.createObjectURL(new Blob([content], { type }));
  const link = document.createElement('a');
  link.href = url;
  link.download = name;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 60_000);
}

export function downloadJson(name: string, value: unknown): void {
  downloadFile(name, 'application/json', `${JSON.stringify(value, null, 2)}\n`);
}
