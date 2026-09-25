"""Standard IATA delay codes used by the schedule delay workflow.

The numeric and two-letter forms follow IATA AHM 730/731.  The labels are
kept deliberately short for a mobile selector; a free-text detail remains
part of every authorization record.
"""

DELAY_CODES = (
    ("09", "SG", "Ground time below minimum"),
    ("31", "GD", "Aircraft documentation late or inaccurate"),
    ("32", "GL", "Loading or unloading"),
    ("33", "GE", "Loading equipment unavailable"),
    ("34", "GS", "Servicing equipment unavailable"),
    ("35", "GC", "Aircraft cleaning"),
    ("36", "GF", "Fueling or defueling"),
    ("37", "GB", "Catering"),
    ("38", "GU", "ULD or pallet service"),
    ("39", "GT", "Technical equipment unavailable"),
    ("41", "TD", "Aircraft defect"),
    ("42", "TM", "Scheduled maintenance late release"),
    ("43", "TN", "Unscheduled maintenance"),
    ("44", "TS", "Maintenance spares or equipment"),
    ("45", "TA", "AOG spares"),
    ("46", "TC", "Aircraft change for technical reason"),
    ("47", "TL", "Standby aircraft unavailable"),
    ("48", "TV", "Scheduled cabin configuration or version change"),
    ("51", "DF", "Damage during flight operations"),
    ("52", "DG", "Damage during ground operations"),
    ("55", "ED", "Departure control system"),
    ("56", "EC", "Cargo preparation or documentation"),
    ("57", "EF", "Flight plan late or missing"),
    ("58", "EO", "Other automated system"),
    ("61", "FP", "Flight plan amendment or late completion"),
    ("62", "FF", "Operational requirements"),
    ("63", "FT", "Late crew boarding or departure procedures"),
    ("64", "FS", "Flight deck crew shortage or legality"),
    ("65", "FR", "Flight deck crew special request or error"),
    ("66", "FL", "Late cabin crew boarding or departure procedures"),
    ("67", "FC", "Cabin crew shortage or legality"),
    ("68", "FA", "Cabin crew special request or error"),
    ("69", "FB", "Captain request for security or extraordinary checks"),
    ("71", "WO", "Departure-station weather"),
    ("72", "WT", "Destination-station weather"),
    ("73", "WR", "En-route or alternate weather"),
    ("75", "WI", "Deicing"),
    ("76", "WS", "Snow, ice, water or sand removal"),
    ("77", "WG", "Ground handling impaired by weather"),
    ("81", "AT", "ATFM restriction due to demand or capacity"),
    ("82", "AX", "ATFM restriction due to staff or equipment"),
    ("83", "AE", "ATFM restriction at destination"),
    ("84", "AW", "ATFM restriction due to weather"),
    ("85", "AS", "Mandatory security"),
    ("86", "AG", "Immigration, customs or health"),
    ("87", "AF", "Airport facilities"),
    ("88", "AD", "Restrictions at destination airport"),
    ("89", "AM", "Restrictions at departure airport"),
    ("91", "RL", "Load connection"),
    ("92", "RT", "Through check-in error"),
    ("93", "RA", "Late inbound aircraft rotation"),
    ("94", "RS", "Late inbound cabin crew rotation"),
    ("95", "RC", "Late inbound crew rotation"),
    ("96", "RO", "Operations control or rerouting"),
    ("99", "MX", "Other reason"),
)

BY_CODE = {numeric: {"code": numeric, "alpha": alpha, "label": label}
           for numeric, alpha, label in DELAY_CODES}


def as_json():
    return list(BY_CODE.values())
