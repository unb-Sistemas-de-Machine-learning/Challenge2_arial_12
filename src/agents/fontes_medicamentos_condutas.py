"""Trechos do corpus-v1.0.0 conferidos para as decisões dos critérios 1 e 2."""

from src.agents.fontes_imunizacao import FonteRegra

FONTES: dict[str, tuple[FonteRegra, ...]] = {
    "aines_gravidade": (
        FonteRegra(
            "ms-dengue-6ed-sinais-de-alarme-p18-c01",
            "DOC-MS-PROTOCOLO-DENGUE",
            "dengue",
            "sinais_de_alarme",
            "734f5bbb7062848d506a7a8e8a5ccd04a2c3501da742ddfca139398a5b37307d",
        ),
    ),
    "aines": (
        FonteRegra(
            "ms-dengue-6ed-contraindicacoes-p29-c03",
            "DOC-MS-PROTOCOLO-DENGUE",
            "dengue",
            "contraindicacoes",
            "b800741acb0d68314ff273e4f47f337442581d430d62f0fd4f6fba4e907a6747",
        ),
    ),
    "dengue_cuidados": (
        FonteRegra(
            "ms-dengue-6ed-manejo-clinico-p29-c04",
            "DOC-MS-PROTOCOLO-DENGUE",
            "dengue",
            "manejo_clinico",
            "33aa2949c5042d6d9427d5bd5d7e72066a7291d4f32a2f59b2f51147a204840d",
        ),
    ),
    "dengue_avaliacao": (
        FonteRegra(
            "ms-dengue-6ed-condutas-gerais-p26-c01",
            "DOC-MS-PROTOCOLO-DENGUE",
            "dengue",
            "condutas_gerais",
            "0b2c81af10bb32040d10b5ee751c55b093bfe34ea078bc3b9c97578ad15026a7",
        ),
    ),
    "dengue_sinais": (
        FonteRegra(
            "ms-dengue-6ed-sinais-de-alarme-p13-c03",
            "DOC-MS-PROTOCOLO-DENGUE",
            "dengue",
            "sinais_de_alarme",
            "576748c1d3cfb541bbebdc6e9c8ef9df41d1823d5f9399d60c1f4eb461d44bc3",
        ),
        FonteRegra(
            "ms-dengue-6ed-sinais-de-alarme-p56-c03",
            "DOC-MS-PROTOCOLO-DENGUE",
            "dengue",
            "sinais_de_alarme",
            "9270ec0e06ccb832687cd408013fb8d47642f5d230bac4f899971455695771e5",
        ),
    ),
    "dengue_analgesicos": (
        FonteRegra(
            "ms-dengue-6ed-manejo-clinico-p29-c02",
            "DOC-MS-PROTOCOLO-DENGUE",
            "dengue",
            "manejo_clinico",
            "47663d7f20e81552be3d1c3b3e24df3da0b7e19b989ec2b2b534e3b4c69412db",
        ),
        FonteRegra(
            "ms-dengue-6ed-manejo-clinico-p32-c02",
            "DOC-MS-PROTOCOLO-DENGUE",
            "dengue",
            "manejo_clinico",
            "9114bbd27d50f5e3a80b504c9e97b2ae619aaed0b824615fe60f8e4f22f40cc8",
        ),
    ),
    "malaria_diagnostico": (
        FonteRegra(
            "ms-malaria-3ed-manejo-clinico-p69-c01",
            "DOC-MS-GUIA-MALARIA",
            "malaria",
            "manejo_clinico",
            "a87e499df5ab3d840263d240e1ef5774abf067bf2b669d0c68e44845edb3abb2",
        ),
    ),
    "malaria_sinais": (
        FonteRegra(
            "ms-malaria-3ed-sinais-de-alarme-p22-c03",
            "DOC-MS-GUIA-MALARIA",
            "malaria",
            "sinais_de_alarme",
            "bc40fa9f003f5f58b1710630c8fc0788aac2b5c28806e196175f12a71b179402",
        ),
    ),
    "malaria_sinais_extra": (
        FonteRegra(
            "ms-malaria-3ed-sinais-de-alarme-p23-c01",
            "DOC-MS-GUIA-MALARIA",
            "malaria",
            "sinais_de_alarme",
            "d3dc15103c33f5b4f643b5c84b21857f4133127f34c4abc8a43f49d2b5395d8f",
        ),
    ),
    "ibuprofeno_restricao": (
        FonteRegra(
            "anvisa-bula-ibuprofeno-contraindicacoes-p03-c01",
            "DOC-ANVISA-BULA-IBUPROFENO",
            "ibuprofeno",
            "contraindicacoes",
            "8b81a0064cd47481100367dcec7e5cc0d55ae6ad5f26ef9081bd9b4cee08c6dd",
        ),
    ),
    "ibuprofeno_alergia": (
        FonteRegra(
            "anvisa-bula-ibuprofeno-contraindicacoes-p02-c02",
            "DOC-ANVISA-BULA-IBUPROFENO",
            "ibuprofeno",
            "contraindicacoes",
            "63bfa63cff79e0a0e1844eea17d61fdfd3b207b9d9de4d8729d2b5b2a79934ab",
        ),
    ),
    "ibuprofeno_indicacao": (
        FonteRegra(
            "anvisa-bula-ibuprofeno-indicacoes-p02-c01",
            "DOC-ANVISA-BULA-IBUPROFENO",
            "ibuprofeno",
            "indicacoes",
            "fc0bd754fce9aeb670df91d4711ab59c922cbe1a318ca932c5c24ff2595ec002",
        ),
    ),
    "ibuprofeno_gravidez": (
        FonteRegra(
            "anvisa-bula-ibuprofeno-gravidez-e-lactacao-p06-c02",
            "DOC-ANVISA-BULA-IBUPROFENO",
            "ibuprofeno",
            "gravidez_e_lactacao",
            "b51656545f7a93d1f913d4b9c49cba64ba102b445ede98269989e34dfacbaf7a",
        ),
    ),
    "aas_restricao": (
        FonteRegra(
            "anvisa-bula-aas-contraindicacoes-p03-c01",
            "DOC-ANVISA-BULA-AAS",
            "acido_acetilsalicilico",
            "contraindicacoes",
            "f602cc7981ba2a6581cb133ca469a64161af3ef4913e57a523943f5869691c86",
        ),
    ),
    "aas_alergia": (
        FonteRegra(
            "anvisa-bula-aas-contraindicacoes-p02-c03",
            "DOC-ANVISA-BULA-AAS",
            "acido_acetilsalicilico",
            "contraindicacoes",
            "f68b0bed8ddf9b1d9d0a8cea0fdc4724ffb3a5ee5aa3f4fe3463745517b4658a",
        ),
    ),
    "dipirona_alergia": (
        FonteRegra(
            "anvisa-bula-dipirona-contraindicacoes-p02-c02",
            "DOC-ANVISA-BULA-DIPIRONA",
            "dipirona",
            "contraindicacoes",
            "01ba6e9901f6827c7a865e816b67298546f98a70641dfe1c3d15d640b8e377a6",
        ),
    ),
    "dipirona_indicacao": (
        FonteRegra(
            "anvisa-bula-dipirona-indicacoes-p02-c01",
            "DOC-ANVISA-BULA-DIPIRONA",
            "dipirona",
            "indicacoes",
            "57580a8cdeeeb00f796d7388bb69a56f0f778552c6abe6a96a8c8744cfdebb9c",
        ),
    ),
    "paracetamol_alergia": (
        FonteRegra(
            "anvisa-bula-paracetamol-contraindicacoes-p02-c02",
            "DOC-ANVISA-BULA-PARACETAMOL",
            "paracetamol",
            "contraindicacoes",
            "5690bf197ed361cb072a3f968df4a1d6d8689d554dee19d39917812104ac955f",
        ),
    ),
    "paracetamol_indicacao": (
        FonteRegra(
            "anvisa-bula-paracetamol-indicacoes-p02-c01",
            "DOC-ANVISA-BULA-PARACETAMOL",
            "paracetamol",
            "indicacoes",
            "d13c03935af52fb38c0128b1f00cdbcf113880c0b4553d856bb5ddcd9109fe0d",
        ),
    ),
}
