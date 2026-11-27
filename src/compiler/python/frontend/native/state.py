"""Binding-scoped state the native import owners share."""

from __future__ import annotations

from ...syntax.grammar import GrammarRepository


class NativeBindingState:
    """The facts one resolution accumulates and every import owner reads and consumes.

    The importer resets the per-binding facts before each binding and checks
    afterwards that the owners consumed every one the manifest named. The
    declaration table and the layouts span the whole resolution.
    """

    def __init__(self):
        self.grammar = GrammarRepository.canonical()
        self.declarations = {}
        self.native_types = {}
        self.origin = None
        self.layouts = {}
        self.records = {}
        self.expanded_records = set()
        self.borrows = set()
        self.realtime = set()
        self.layout_identities = {}
        self.interfaces = {}
        self.interface_names = {}
        self.binding_layouts = {}
        self.input_classes = []
        self.requires_selector = False
        self.resources = {}
        self.resource_types = {}
        self.resource_records = {}
        self.resource_operations = set()
        self.binding_operations = set()
        self.unmanaged_handles = {}
        self.unmanaged_owners = {}
        self.pointer_bits = 64
        self.callback_operations = set()
        self.callback_exports = {}
        self.owned_results = set()
        self.borrowed_results = {}
        self.resource_borrows = set()
        self.callbacks = {}
        self.main_thread_globals = set()
        self.static_globals = set()
        self.resource_parameters = {}
        self.resource_results = {}
        self.record_private_fields = {}
        self.record_resource_fields = {}
        self.string_views = {}
        self.used_string_views = set()
        self.copied_outputs = {}
        self.com_binding = False
        self.com_tables = {}
        self.error_outputs = set()
