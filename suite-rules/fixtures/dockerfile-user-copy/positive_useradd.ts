const created = /\buseradd\b.*(?:--uid[ =]|-u\s+)1000/;

export function createsProof(line: string): boolean {
  return created.test(line);
}
