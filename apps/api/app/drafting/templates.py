"""The template library: standard letters, declarations and forms Indian tenders ask bidders to submit.

Written for this app. Markup (also what drafts are stored in, so a user's edit uses the same rules):
- `# Heading`, `## Subheading`; paragraphs are separated by a blank line, single line breaks are kept;
- table rows `| cell | cell |` (the first row is the header);
- `{company.legal_name}`-style fields, filled from the company profile and the tender (app/drafting/fill.py);
- `[[signature]]` (the signatory block, with the signature and seal images when the library has them),
  `[[turnover_table]]` (the profile's turnover years).
A field with no value becomes a blank line to fill by hand, and the draft lists it as missing.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Template:
    key: str
    title: str
    category: str  # Letter | Declaration | Undertaking | Form | Statement
    description: str
    keywords: tuple[str, ...]  # words in a tender's annexure or document name that call for this template
    body: str
    letterhead: bool = True  # printed on the company letterhead


_TO = """To,
{tender.authority}

Subject: {subject}
Reference: Tender No. {tender.reference_no} ({tender.id}) - {tender.title}"""

TEMPLATES: tuple[Template, ...] = (
    Template(
        key="covering_letter",
        title="Covering letter for bid submission",
        category="Letter",
        description="Letter submitting the bid, listing what is enclosed.",
        keywords=("covering letter", "cover letter", "bid submission letter", "letter of bid", "bid letter", "tender submission letter", "bid form"),
        body=_TO.replace("{subject}", "Submission of bid") + """

Dear Sir/Madam,

We, {company.legal_name}, having our registered office at {company.address}, hereby submit our bid for the above tender. We have read and understood the tender document, including all its terms, conditions, annexures and corrigenda, and we accept them without any condition or deviation.

Our bid remains valid for {tender.bid_validity_days} days from the last date of bid submission. The earnest money deposit of Rs. {tender.emd} and the tender fee, or our request for their exemption, are submitted as required by the tender.

We confirm that all information and documents submitted with this bid are true and correct. We understand that the Tender Inviting Authority is not bound to accept the lowest or any bid.

Contact for this bid: {signatory.name}, {signatory.designation}; phone {company.phone}; e-mail {company.email}.

[[signature]]""",
    ),
    Template(
        key="bidder_information",
        title="Bidder's general information",
        category="Form",
        description="Company particulars: registrations, address, contacts and bank details.",
        keywords=("bidder information", "bidder's information", "bidder's particulars", "bidders particulars", "bidder particulars", "particulars of bidder", "particulars of the bidder", "bidder profile", "company profile", "firm profile", "general information", "details of bidder", "information about the bidder", "bidder details"),
        body="""# Bidder's General Information

Tender No. {tender.reference_no} ({tender.id})
Name of work: {tender.title}

| Particular | Details |
| Name of the bidder | {company.legal_name} |
| Registered office address | {company.address} |
| Year of incorporation | {company.year} |
| Corporate Identity Number (CIN) | {company.cin} |
| PAN | {company.pan} |
| GSTIN | {company.gstin} |
| Udyam (MSME) registration number | {company.udyam} |
| Authorised signatory | {signatory.name}, {signatory.designation} |
| Telephone / mobile | {company.phone} |
| E-mail | {company.email} |
| Bank account name | {company.bank_account_name} |
| Bank account number | {company.bank_account_number} |
| IFSC | {company.bank_ifsc} |
| Bank and branch | {company.bank_name_branch} |

[[signature]]""",
    ),
    Template(
        key="non_blacklisting",
        title="Declaration of not being blacklisted or debarred",
        category="Declaration",
        description="The bidder is not blacklisted, banned or debarred by any government body.",
        keywords=("blacklist", "black list", "black-list", "debar", "banned", "banning", "non-blacklisting", "not blacklisted"),
        body="""# Declaration Regarding Blacklisting and Debarment

""" + _TO.replace("{subject}", "Declaration of not being blacklisted or debarred") + """

I, {signatory.name}, {signatory.designation} of {company.legal_name}, hereby declare that our firm has not been blacklisted, banned, suspended or debarred by any Central or State Government department, public sector undertaking, autonomous body or local authority, and that no such action is in force against the firm or any of its directors on the date of submission of this bid.

If this declaration is found to be false at any stage, the Tender Inviting Authority may reject our bid, forfeit the earnest money deposit, cancel any contract awarded and take any other action permitted by law.

[[signature]]""",
    ),
    Template(
        key="acceptance_of_terms",
        title="Undertaking of acceptance of tender terms and conditions",
        category="Undertaking",
        description="Unconditional acceptance of the tender's terms, conditions and corrigenda.",
        keywords=("acceptance of terms", "acceptance of tender", "tender acceptance", "unconditional acceptance", "terms and conditions", "acceptance letter", "letter of acceptance of tender conditions"),
        body="""# Undertaking of Acceptance of Tender Terms and Conditions

""" + _TO.replace("{subject}", "Acceptance of terms and conditions of the tender") + """

Dear Sir/Madam,

1. I/We have downloaded the tender document(s) for the above work from the e-procurement portal, and have read and understood all its terms and conditions, scope of work, specifications, annexures and corrigenda.

2. I/We accept all the terms and conditions of the tender unconditionally and in full, without any deviation, and will abide by them.

3. I/We have not tampered with or modified the tender document in any manner. If any tampering or modification is found, the bid may be rejected and the earnest money deposit forfeited.

4. I/We understand that the Tender Inviting Authority may accept or reject any bid, wholly or in part, without assigning any reason.

[[signature]]""",
    ),
    Template(
        key="authorisation_letter",
        title="Letter of authorisation for the signatory",
        category="Letter",
        description="Authorises the signatory to sign and submit the bid and act for the company.",
        keywords=("authorisation", "authorization", "authority letter", "letter of authority", "authorised signatory", "authorized signatory", "board resolution"),
        body="""# Letter of Authorisation

""" + _TO.replace("{subject}", "Authorisation to sign and submit the bid") + """

This is to certify that {signatory.name}, {signatory.designation} of {company.legal_name}, whose specimen signature appears below, is authorised to sign and submit the bid for the above tender, to attend meetings, to sign correspondence, agreements and other documents, and to act on behalf of the company in all matters relating to this tender and any contract arising from it.

Specimen signature of the authorised signatory: ______________________

[[signature]]""",
    ),
    Template(
        key="no_relative",
        title="Declaration of no near relative in the department",
        category="Declaration",
        description="No near relative of the bidder works in the department inviting the tender.",
        keywords=("near relative", "relative", "relationship", "kith and kin", "related to any officer"),
        body="""# Declaration Regarding Near Relatives

""" + _TO.replace("{subject}", "Declaration regarding near relatives employed in the department") + """

I, {signatory.name}, {signatory.designation} of {company.legal_name}, hereby declare that none of my near relatives, nor any director or partner of the firm or their near relatives, is employed in {tender.organisation} in a position connected with this tender.

I understand that if this declaration is found to be incorrect, the bid or any contract awarded may be cancelled and the earnest money deposit or security deposit forfeited.

[[signature]]""",
    ),
    Template(
        key="mse_emd_exemption",
        title="Request for EMD and tender fee exemption (MSE)",
        category="Letter",
        description="Asks for exemption from EMD and tender fee as a registered Micro or Small Enterprise.",
        keywords=("exemption", "emd exemption", "msme", "mse", "micro and small", "udyam", "nsic"),
        body=_TO.replace("{subject}", "Request for exemption from earnest money deposit and tender fee") + """

Dear Sir/Madam,

We, {company.legal_name}, are registered as a Micro/Small Enterprise under Udyam registration number {company.udyam}. Under the Public Procurement Policy for Micro and Small Enterprises Order, 2012, registered Micro and Small Enterprises are exempted from paying earnest money deposit and tender fee.

We therefore request exemption from the earnest money deposit of Rs. {tender.emd} and from the tender fee for the above tender. A copy of our Udyam registration certificate is enclosed.

We undertake that our registration is valid on the date of bid submission and covers the goods or services of this tender.

[[signature]]""",
    ),
    Template(
        key="turnover_statement",
        title="Annual turnover statement",
        category="Statement",
        description="Turnover for the last financial years, from the company profile (to be certified by a CA if the tender asks).",
        keywords=("turnover", "annual turnover", "financial capability", "financial turnover", "average annual turnover", "financial statement"),
        body="""# Statement of Annual Turnover

Name of the bidder: {company.legal_name}
PAN: {company.pan}
Tender No. {tender.reference_no} ({tender.id})

The annual turnover of the bidder for the financial years below, as per the audited accounts, is:

[[turnover_table]]

We certify that the figures above are true and correct as per the audited financial statements of the company.

[[signature]]

Certified by Chartered Accountant (name, membership number, UDIN, seal): ______________________""",
    ),
    Template(
        key="bank_details",
        title="Bank account details / e-payment mandate",
        category="Form",
        description="Bank details for refund of EMD and payments, with a mandate for electronic transfer.",
        keywords=("bank details", "bank account", "mandate", "ecs", "rtgs", "neft", "e-payment", "electronic payment", "refund of emd"),
        body="""# Bank Account Details and e-Payment Mandate

| Particular | Details |
| Name of the account holder | {company.bank_account_name} |
| Bank account number | {company.bank_account_number} |
| IFSC | {company.bank_ifsc} |
| Bank name and branch | {company.bank_name_branch} |
| PAN | {company.pan} |
| GSTIN | {company.gstin} |
| Contact phone / e-mail | {company.phone} / {company.email} |

We request that refunds of earnest money deposit and payments under this tender or any resulting contract be made to the account above by electronic transfer. A cancelled cheque of this account is enclosed. We will not hold the department responsible for a delay caused by incorrect details given by us.

[[signature]]""",
    ),
    Template(
        key="make_in_india",
        title="Local content self-certificate (Make in India)",
        category="Declaration",
        description="Class-I/Class-II local supplier self-certification under the Public Procurement (Preference to Make in India) Order.",
        keywords=("make in india", "local content", "class-i local supplier", "class i local supplier", "local supplier", "mii", "ppp-mii"),
        body="""# Self-Certificate of Local Content

(Public Procurement (Preference to Make in India) Order, 2017, as amended)

Tender No. {tender.reference_no} ({tender.id}) - {tender.title}

We, {company.legal_name}, hereby certify that the goods/services/works offered in this bid have local content of ______ per cent, and that we are a Class-I local supplier / Class-II local supplier (strike out whichever does not apply) as defined in the Order.

The local value addition is made at: ______________________ (location).

We understand that a false declaration is a breach of the Code of Integrity under Rule 175(1)(i)(h) of the General Financial Rules, for which we may be debarred for up to two years, along with any other action permitted by law.

[[signature]]""",
    ),
    Template(
        key="land_border",
        title="Declaration regarding bidders from countries sharing a land border with India",
        category="Declaration",
        description="Compliance with the restrictions on bidders from countries sharing a land border with India (Rule 144(xi) GFR).",
        keywords=("land border", "sharing land border", "rule 144", "144 (xi)", "144(xi)", "border with india"),
        body="""# Declaration Regarding Land Border Countries

Tender No. {tender.reference_no} ({tender.id})

I have read the clause regarding restrictions on procurement from a bidder of a country which shares a land border with India. I certify that {company.legal_name} is not from such a country, or, if from such a country, is registered with the Competent Authority. I hereby certify that this bidder fulfils all requirements in this regard and is eligible to be considered.

[[signature]]""",
    ),
    Template(
        key="no_litigation",
        title="Declaration of no pending litigation or arbitration",
        category="Declaration",
        description="States that no litigation, arbitration or criminal case affecting the bid is pending.",
        keywords=("litigation", "arbitration", "court case", "legal proceedings", "pending cases", "criminal case"),
        body="""# Declaration Regarding Litigation

""" + _TO.replace("{subject}", "Declaration regarding litigation and arbitration") + """

We hereby declare that no litigation, arbitration or criminal proceedings are pending against {company.legal_name} or its directors that could affect our ability to perform the contract, and that the company has not been convicted of any offence relating to its business in the last five years, except as stated below:

Details (if any): ______________________

[[signature]]""",
    ),
    Template(
        key="statutory_details",
        title="Statutory registration details",
        category="Form",
        description="GST, PAN, CIN, Udyam, EPF and ESI registration numbers.",
        keywords=("statutory", "registration details", "gst registration", "pan details", "epf", "esi", "labour registration", "statutory compliance"),
        body="""# Details of Statutory Registrations

Name of the bidder: {company.legal_name}

| Registration | Number |
| PAN | {company.pan} |
| GSTIN | {company.gstin} |
| Corporate Identity Number (CIN) | {company.cin} |
| Udyam (MSME) registration | {company.udyam} |
| EPF code number | {extra.EPF code} |
| ESI code number | {extra.ESI code} |
| Labour licence number | {extra.Labour licence} |

Copies of the registration certificates are enclosed.

[[signature]]""",
    ),
    Template(
        key="genuineness",
        title="Undertaking on the correctness of documents and information",
        category="Undertaking",
        description="All documents and information submitted are genuine and correct.",
        keywords=("genuine", "genuineness", "correctness", "true and correct", "authenticity", "affidavit", "self-declaration", "self declaration", "undertaking"),
        body="""# Undertaking on Correctness of Information

""" + _TO.replace("{subject}", "Undertaking regarding the documents submitted") + """

I, {signatory.name}, {signatory.designation} of {company.legal_name}, hereby undertake that all the information given and the documents uploaded with this bid are genuine, true and correct to the best of my knowledge and belief, and that nothing has been concealed.

If any information or document is found to be false or fabricated at any stage, the Tender Inviting Authority may reject the bid, forfeit the earnest money deposit, cancel the contract, blacklist the firm and take any other action permitted by law.

[[signature]]""",
    ),
    Template(
        key="no_deviation",
        title="No deviation certificate",
        category="Declaration",
        description="The bid conforms to the tender's specifications and conditions with no deviation.",
        keywords=("no deviation", "deviation", "compliance certificate", "conformity"),
        body="""# No Deviation Certificate

""" + _TO.replace("{subject}", "No deviation certificate") + """

We certify that our bid conforms fully to the scope of work, technical specifications and terms and conditions of the tender, and that we have not proposed any deviation, exception or condition. Any deviation found in our bid shall be treated as withdrawn, and the tender's terms shall prevail.

[[signature]]""",
    ),
    Template(
        key="bid_validity",
        title="Undertaking for bid validity",
        category="Undertaking",
        description="The bid stays valid for the period the tender requires.",
        keywords=("bid validity", "validity of bid", "validity of offer", "offer validity"),
        body=_TO.replace("{subject}", "Validity of our bid") + """

Dear Sir/Madam,

We confirm that our bid for the above tender shall remain valid for acceptance for {tender.bid_validity_days} days from the last date of bid submission, and for any further period we agree to on request. We shall not withdraw or modify our bid during this period.

[[signature]]""",
    ),
    Template(
        key="non_collusion",
        title="Certificate of non-collusion",
        category="Declaration",
        description="The bid was prepared independently, without collusion or cartel with other bidders.",
        keywords=("collusion", "non-collusion", "cartel", "independent price", "integrity", "integrity pact", "code of integrity"),
        body="""# Certificate of Non-Collusion and Integrity

""" + _TO.replace("{subject}", "Certificate of non-collusion") + """

We certify that our bid has been prepared independently, without consultation, communication or agreement with any other bidder or competitor about prices, quantities or the decision to bid. We have not offered and will not offer any inducement to any official in connection with this tender, and we will follow the Code of Integrity for Public Procurement.

[[signature]]""",
    ),
    Template(
        key="labour_compliance",
        title="Undertaking for compliance with labour laws",
        category="Undertaking",
        description="For manpower and service contracts: minimum wages, EPF, ESI and other labour laws.",
        keywords=("labour law", "labour laws", "minimum wage", "minimum wages", "manpower", "contract labour", "epf and esi", "statutory obligations"),
        body="""# Undertaking for Compliance with Labour Laws

""" + _TO.replace("{subject}", "Compliance with labour laws") + """

We undertake that, if the contract is awarded to us, we shall pay all persons we deploy at least the minimum wages notified by the appropriate government, deposit EPF and ESI contributions on time, and comply with the Contract Labour (Regulation and Abolition) Act, 1970, the codes on wages and social security and all other applicable labour laws. We shall bear all liabilities arising from them and keep the department indemnified.

EPF code: {extra.EPF code}    ESI code: {extra.ESI code}

[[signature]]""",
    ),
    Template(
        key="experience_statement",
        title="Statement of similar works executed",
        category="Statement",
        description="Table of similar works completed, to fill from work orders and completion certificates.",
        keywords=("similar work", "experience", "past performance", "work experience", "works executed", "list of works", "credentials"),
        body="""# Statement of Similar Works Executed

Name of the bidder: {company.legal_name}
Tender No. {tender.reference_no} ({tender.id})

| Sl. | Name of work / client | Work order no. and date | Value (Rs.) | Completion date | Certificate enclosed |
| 1 |  |  |  |  |  |
| 2 |  |  |  |  |  |
| 3 |  |  |  |  |  |
| 4 |  |  |  |  |  |
| 5 |  |  |  |  |  |

Copies of the work orders and completion certificates are enclosed.

[[signature]]""",
    ),
    Template(
        key="local_office",
        title="Declaration of office in the state",
        category="Declaration",
        description="The bidder has a working office in the state, with its address.",
        keywords=("local office", "office in jharkhand", "office in the state", "branch office", "registered office in"),
        body="""# Declaration Regarding Local Office

""" + _TO.replace("{subject}", "Declaration of office in the state") + """

We declare that {company.legal_name} has a working office at {company.address}, which will be responsible for executing the work and for all correspondence under this tender and any resulting contract.

[[signature]]""",
    ),
    Template(
        key="technical_compliance",
        title="Technical compliance statement",
        category="Statement",
        description="Clause-by-clause compliance with the technical specifications.",
        keywords=("technical compliance", "compliance sheet", "compliance statement", "technical specification", "specification compliance"),
        body="""# Technical Compliance Statement

Tender No. {tender.reference_no} ({tender.id}) - {tender.title}

| Sl. | Specification / requirement as per tender | Offered | Complied (Yes/No) | Remarks |
| 1 |  |  |  |  |
| 2 |  |  |  |  |
| 3 |  |  |  |  |
| 4 |  |  |  |  |
| 5 |  |  |  |  |

We confirm that the goods/services offered comply with all the specifications above.

[[signature]]""",
    ),
)

BY_KEY = {t.key: t for t in TEMPLATES}
# Offered for every tender: what almost every government tender asks for.
ALWAYS = ("covering_letter", "bidder_information", "acceptance_of_terms", "non_blacklisting", "genuineness")
