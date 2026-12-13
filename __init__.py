from .dna_decoder_node import UniversalDNADecoder
from .dna_breeder_node import UniversalDNABreeder
from .image_to_dna_node import ImageToDNAAllocator
from .dna_schema_builder_node import DNASchemaBuilder
from .dna_composer_node import UniversalDNAComposer
from .dna_card_forger_node import DNACardForger

NODE_CLASS_MAPPINGS = {
    "UniversalDNADecoder": UniversalDNADecoder,
    "UniversalDNABreeder": UniversalDNABreeder,
    "ImageToDNAAllocator": ImageToDNAAllocator,
    "DNASchemaBuilder": DNASchemaBuilder,
    "UniversalDNAComposer": UniversalDNAComposer,
    "DNACardForger": DNACardForger,
}

NODE_DISPLAY_NAME_MAPPINGS = {
    "UniversalDNADecoder": "Universal DNA Sequence Decoder",
    "UniversalDNABreeder": "Universal DNA Sequence Breeder",
    "ImageToDNAAllocator": "Image to DNA Genome Allocator",
    "DNASchemaBuilder": "Universal DNA Schema Builder",
    "UniversalDNAComposer": "Universal DNA Interactive Composer",
    "DNACardForger": "Universal DNA Card Forger",
}

WEB_DIRECTORY = "./web"

__all__ = ["NODE_CLASS_MAPPINGS", "NODE_DISPLAY_NAME_MAPPINGS", "WEB_DIRECTORY"]