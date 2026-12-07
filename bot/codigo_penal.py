"""Código penal da cidade: artigo, nome, pena (minutos) e multa ($). Usado no /apreensao."""

ARTIGOS = [
    (1, "Abandonar Veículo em Via Pública", 0, 5000),
    (2, "Obstruir Via Pública", 0, 2500),
    (3, "Conduzir Veículo de Forma Perigosa", 10, 2500),
    (4, "Conduzir Veículo com Avarias", 5, 2500),
    (5, "Estacionar em Local Proibido", 10, 2500),
    (6, "Fugir de Abordagem de Autoridade Policial", 15, 10500),
    (7, "Resistir à Prisão", 20, 10500),
    (8, "Perturbação do Sossego", 30, 10500),
    (9, "Dirigir sob Influência de Substância Entorpecente", 10, 2500),
    (10, "Praticar Corrida Ilegal (racha)", 20, 10000),
    (11, "Conduzir Veículo sem Habilitação", 10, 5500),
    (12, "Omissão de Socorro", 10, 5500),
    (13, "Agressão Física Dolosa", 20, 15000),
    (14, "Ameaça", 15, 5500),
    (15, "Roubo", 20, 10500),
    (16, "Furto Simples", 20, 10500),
    (17, "Atentado ao Pudor", 30, 20500),
    (18, "Calúnia, Difamação e Injúria", 30, 30500),
    (19, "Discurso de Ódio", 20, 15000),
    (20, "Dano ao Patrimônio Público", 15, 10500),
    (21, "Desacato a Servidor Público", 15, 20500),
    (22, "Desobediência", 15, 20500),
    (23, "Suborno a Servidor Público", 10, 10500),
    (24, "Sonegação de Imposto", 10, 5500),
    (25, "Estelionato", 10, 5500),
    (26, "Extorsão", 10, 5500),
    (27, "Receptação", 10, 5500),
    (28, "Falsidade Ideológica", 30, 20500),
    (29, "Falso Testemunho", 15, 15500),
    (30, "Formação de Quadrilha", 30, 30500),
    (31, "Roubo a Caixa Eletrônico", 20, 10500),
    (32, "Roubo a Registradora", 20, 10500),
    (33, "Roubo à Residência", 20, 10500),
    (34, "Homicídio Culposo", 30, 20500),
    (35, "Homicídio Doloso", 30, 20500),
    (36, "Homicídio a Servidor Público", 30, 30500),
    (37, "Latrocínio", 10, 10500),
    (38, "Sequestro", 25, 20500),
    (39, "Tentativa de Homicídio", 10, 10500),
    (40, "Tentativa de Homicídio ao Servidor Público", 30, 30500),
    (41, "Invasão à Base Militar", 30, 30500),
    (42, "Porte Ilegal de Arma de Baixo Calibre", 10, 10500),
    (43, "Porte Ilegal de Arma de Médio Calibre", 20, 20500),
    (44, "Porte Ilegal de Arma de Alto Calibre", 30, 30500),
    (45, "Porte de Munição Ilegal", 10, 10500),
    (46, "Porte de Itens Ilegais", 10, 10500),
    (47, "Porte de Dinheiro Sujo", 20, 20500),
    (48, "Ocultação Facial", 10, 10500),
    (49, "Ocultação de Cadáver", 30, 10500),
    (50, "Tráfico de Armas de Fogo", 30, 30500),
    (51, "Tráfico de Drogas Ilícitas", 25, 25500),
    (52, "Tráfico de Munições", 25, 25500),
    (53, "Contrabando de Armamento de Uso Restrito", 25, 25500),
    (54, "Obstrução de Justiça", 10, 10500),
    (55, "Destruir, Suprimir ou Ocultar Provas", 10, 10500),
    (56, "Denunciação Caluniosa", 10, 10500),
    (57, "Incitação Pública à Prática de Crime", 30, 30000),
    (58, "Insubordinação", 10, 10500),
    (59, "Vazamento de Informação Sigilosa ou Estratégica", 10, 10500),
    (60, "Abandono de Viatura", 10, 10500),
    (61, "Utilizar Indevidamente Uniforme ou Insígnias da Corporação", 10, 10500),
    (62, "Omissão de Socorro ao Servidor Público", 10, 10500),
    (63, "Abandono de Posto durante o Serviço", 10, 10500),
    (64, "Dano ao Patrimônio Militar", 10, 10500),
    (65, "Corrupção Ativa ou Passiva", 10, 10500),
    (66, "Prevaricação", 10, 10500),
    (67, "Exercer Atividade Empresarial sem Alvará de Funcionamento", 30, 30000),
    (68, "Falsificação de Documentos", 20, 20500),
    (69, "Roubo de Veículos Públicos", 15, 15500),
    (70, "Ação de Pequeno Porte", 10, 10500),
    (71, "Ação de Médio Porte", 20, 20500),
    (72, "Ação de Grande Porte", 25, 30500),
    (73, "Uso de Equipamento Balístico", 10, 10500),
    (74, "Uso de Fardamento Policial", 10, 10500),
    (75, "Roubo de Viatura", 10, 10500),
    (78, "Desacato ao Alto Comando", 30, 30500),
]

POR_NUMERO = {a[0]: a for a in ARTIGOS}


def dinheiro(valor) -> str:
    """10500 -> '$10.500'"""
    return "$" + f"{int(valor):,}".replace(",", ".")


def rotulo(num) -> str:
    n, nome, _, _ = POR_NUMERO[num]
    return f"Art. {n} - {nome}"


def detalhe(num) -> str:
    _, _, minutos, multa = POR_NUMERO[num]
    return f"{minutos} minutos · {dinheiro(multa)}"


def grupos(tamanho=25):
    """Artigos em blocos de até 25 (limite de opções de um menu do Discord)."""
    return [ARTIGOS[k:k + tamanho] for k in range(0, len(ARTIGOS), tamanho)]


def calcular(nums):
    """(pena total em minutos, multa total) dos artigos escolhidos."""
    nums = [n for n in nums if n in POR_NUMERO]
    return sum(POR_NUMERO[n][2] for n in nums), sum(POR_NUMERO[n][3] for n in nums)


def aplicar_reducao(pena, multa, porcento):
    """Desconta `porcento` (0 a 100) da pena e da multa. Arredonda para o inteiro mais próximo."""
    fator = (100 - porcento) / 100
    return int(pena * fator + 0.5), int(multa * fator + 0.5)


def ler_porcentagem(texto):
    """'20', '20%', '12,5' -> número entre 0 e 100; vazio -> 0; inválido -> None."""
    t = (texto or "").strip().replace("%", "").replace(",", ".").strip()
    if not t:
        return 0
    try:
        v = float(t)
    except ValueError:
        return None
    if not 0 <= v <= 100:
        return None
    return int(v) if v == int(v) else v
