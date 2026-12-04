#!/usr/bin/env python3
"""Inventory observed release XML structure without exporting source values.

This is sample evidence, not a complete SimBrief schema or unit specification.
Element text remains text; numeric-looking identifiers must not be coerced.
"""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import xml.etree.ElementTree as ET
from release_field_definitions import define

TABS = {
    'flight': ('Flight overview', 'general aircraft crew'),
    'airports': ('Airports and alternates', 'origin destination alternate takeoff_altn enroute_altn enroute_station'),
    'route': ('Route and navigation', 'navlog alternate_navlog'),
    'etops': ('ETOPS', 'etops'),
    'fuel': ('Fuel', 'fuel fuel_extra'),
    'times': ('Times', 'times'),
    'weights': ('Weights', 'weights'),
    'performance': ('Takeoff and landing performance', 'tlr impacts'),
    'weather': ('Weather and tracks', 'weather sigmets tracks'),
    'notams': ('NOTAMs', 'notams'),
    'atc': ('ATC and prefiling', 'atc prefile vatsim_prefile ivao_prefile pilotedge_prefile poscon_prefile apoc_prefile isfp_prefile skylite_prefile'),
    'assets': ('Maps and exports', 'files fms_downloads images links map_data'),
    'source': ('Source and advanced data', 'params text database_updates api_params offset_data offset_length'),
}
WORDS = {'etops':'ETOPS', 'icao':'ICAO', 'iata':'IATA', 'faa':'FAA', 'atc':'ATC',
         'fob':'fuel on board', 'est':'estimated', 'min':'minimum', 'max':'maximum',
         'div':'diversion', 'apt':'airport', 'pos':'position', 'lat':'latitude',
         'long':'longitude', 'rwy':'runway', 'metar':'METAR', 'taf':'TAF',
         'atis':'ATIS', 'notam':'NOTAM', 'tlr':'TLR', 'zfw':'zero fuel weight',
         'tow':'takeoff weight', 'ldw':'landing weight', 'ete':'elapsed time enroute'}


def label(tag):
    return ' '.join(WORDS.get(w, w) for w in tag.replace('-', '_').split('_'))


def catalog(raw):
    root = ET.fromstring(raw)
    nodes = {}
    def walk(element, path, repeated_ancestors):
        node = nodes.setdefault(path, {
            'path': path, 'tag': element.tag, 'label': label(element.tag),
            'label_status': 'suggested_from_tag', 'occurrences': 0,
            'empty_occurrences': 0, 'text_occurrences': 0,
            'child_paths': [], 'attribute_names': [],
            'max_occurrences_per_parent': 0, 'repeated_ancestor_paths': [],
            'storage_type': 'xml_text',
            'semantic_status': 'observed_structure_only',
            'unit': None,
        })
        node['occurrences'] += 1
        text = (element.text or '').strip()
        node['empty_occurrences'] += int(not text and not len(element) and not element.attrib)
        node['text_occurrences'] += int(bool(text))
        node['attribute_names'] = sorted(set(node['attribute_names']) | set(element.attrib))
        node['repeated_ancestor_paths'] = sorted(set(node['repeated_ancestor_paths']) | set(repeated_ancestors))
        counts = Counter(c.tag for c in element)
        for child in element:
            cp = path + '/' + child.tag
            if cp not in node['child_paths']:
                node['child_paths'].append(cp)
            walk(child, cp, repeated_ancestors + ([cp] if counts[child.tag] > 1 else []))
            nodes[cp]['max_occurrences_per_parent'] = max(nodes[cp]['max_occurrences_per_parent'], counts[child.tag])
    walk(root, '/' + root.tag, [])
    nodes['/' + root.tag]['max_occurrences_per_parent'] = 1
    for node in nodes.values():
        node['kind'] = 'container' if node['child_paths'] else ('field' if node['text_occurrences'] else 'empty_unknown')
        node['repeats_within_parent'] = node['max_occurrences_per_parent'] > 1
        node['collection_contexts'] = [p for p in node['repeated_ancestor_paths'] if p != node['path']]
    for node in nodes.values():
        node.update(define(node))
    sections = [e.tag for e in root]
    tabs = [{'id': key, 'label': name, 'status': 'proposed_editor_grouping',
             'sections': [s for s in tags.split() if s in sections]}
            for key, (name, tags) in TABS.items()]
    assigned = {s for tab in tabs for s in tab['sections']}
    if set(sections) - assigned:
        tabs.append({'id': 'unclassified', 'label': 'Unclassified', 'status': 'needs_review',
                     'sections': sorted(set(sections) - assigned)})
    return {
        'catalog_version': 2, 'source_sha256': hashlib.sha256(raw).hexdigest(),
        'scope': 'All observed element paths and attribute names in one supplied XML; no source values exported.',
        'limitations': [
            'Not a vendor schema. Presence, repetition and emptiness describe this sample only.',
            'Labels and editor tabs are suggestions, not verified field definitions.',
            'Units, encoded values, sentinel meanings and semantic types require separate confirmation.',
            'Empty sections have unknown child structure; other releases may add fields or repeat singleton records.',
            'Paths identify record shapes, not individual records; preserve XML order and nested collection context.',
            'Embedded HTML, JSON and URLs are opaque source text, not executable instructions or resolved resources.',
            'Do not infer ETOPS applicability from extra fuel: general/is_etops and fuel/etops are distinct fields.',
        ],
        'summary': {'root': root.tag, 'top_level_sections': len(root),
                    'unique_element_paths': len(nodes), 'element_instances': sum(n['occurrences'] for n in nodes.values())},
        'editor_defaults': {
            'source_data_editable': False,
            'default_format': 'raw',
            'format_controls_are_proposals': True,
            'repeat_context': 'Bind nested fields within their owning record; preserve source order.',
            'conditional_groups': {'etops': '/OFP/general/is_etops == 1'},
            'etops_related_paths': ['/OFP/general/is_etops', '/OFP/fuel/etops', '/OFP/times/etopsfuel_time', '/OFP/atc/fir_etops', '/OFP/weather/etops_metar', '/OFP/weather/etops_taf'],
        },
        'semantic_summary': dict(Counter(n['semantic_status'] for n in nodes.values())),
        'editor_tabs': tabs, 'nodes': list(nodes.values()),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('xml', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    result = catalog(args.xml.read_bytes())
    args.output.write_text(json.dumps(result, indent=2) + '\n')
    print(json.dumps(result['summary']))


if __name__ == '__main__':
    main()
