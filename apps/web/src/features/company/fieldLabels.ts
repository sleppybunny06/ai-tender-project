/** Human names for company profile fields and for details read from documents. */
export const FIELD_LABELS: Record<string, string> = {
  legal_name: "Legal name",
  registered_address: "Registered address",
  pan: "PAN",
  gstin: "GSTIN",
  cin: "CIN",
  udyam: "Udyam number",
  year_of_incorporation: "Year of incorporation",
  signatory_name: "Signatory's name",
  signatory_designation: "Signatory's designation",
  phone: "Phone",
  email: "E-mail",
  bank_account_name: "Bank account name",
  bank_account_number: "Bank account number",
  bank_ifsc: "IFSC",
  bank_name_branch: "Bank and branch",
  valid_from: "Valid from",
  valid_until: "Valid until",
  doc_type: "Document type",
  net_worth: "Net worth",
};

export function fieldLabel(key: string): string {
  if (key.startsWith("turnover:")) return `Turnover ${key.slice(9)}`;
  if (key.startsWith("net_worth:")) return `Net worth ${key.slice(10)}`;
  return FIELD_LABELS[key] ?? key;
}
