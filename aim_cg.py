"""TPS-writer access to the CCI aim-CG packet (cg_fleets). A request is
distinct from achieved balance: never print it as an achieved CG."""
from cg_fleets import packet_from_ofp


def planned_737_tow_cg(root, aircraft=None):
    """The 737 TOW planning CG: the CCI packet's own aim CG, so the TPS and
    the loader cannot disagree."""
    return packet_from_ofp(root)['aim_cg']['value']


def target_from_ofp(root):
    """The CCI packet for a standalone OFP; never an achieved CG."""
    return packet_from_ofp(root)
