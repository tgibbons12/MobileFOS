"""Readable DECS XML export; binary documents remain in the document viewer."""
import re
import xml.etree.ElementTree as ET

_ITEMS = {'runways':'runway', 'configurations':'configuration', 'simbriefRunways':'runway', 'availableScenarios':'scenario',
          'waypointProfiles':'waypoint', 'alternateWaypointProfiles':'waypoint',
          'levels':'level', 'airports':'airport', 'performanceConditions':'condition'}


def packet_xml(packet):
    root = ET.Element('DECSPacket')
    def append(parent, key, value):
        # Report identifiers can contain characters disallowed in XML names.
        name = str(key)
        node = ET.SubElement(parent, name if re.fullmatch(r'[A-Za-z_][A-Za-z0-9_.-]*', name) else 'entry')
        if node.tag == 'entry' and name != 'entry':
            node.set('key', name)
        if value is None:
            node.set('nil', 'true')
        elif isinstance(value, dict):
            for child, item in value.items():
                append(node, child, item)
        elif isinstance(value, list):
            for item in value:
                append(node, _ITEMS.get(name, 'item'), item)
        elif isinstance(value, bool):
            node.text = 'true' if value else 'false'
        else:
            # XML 1.0 excludes control characters even inside escaped text.
            node.text = ''.join(c for c in str(value) if c in '\t\n\r' or 0x20 <= ord(c) <= 0xD7FF or 0xE000 <= ord(c) <= 0xFFFD or 0x10000 <= ord(c) <= 0x10FFFF)
    for key, value in packet.items():
        if key == 'documents':
            value = {k: ({'available':bool(v)} if k.endswith('_b64') or k == 'master_tps_text' else v) for k,v in value.items()}
        append(root, key, value)
    ET.indent(root, space='  ')
    return ET.tostring(root, encoding='utf-8', xml_declaration=True).decode('utf-8')
