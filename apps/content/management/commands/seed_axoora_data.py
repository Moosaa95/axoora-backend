from django.core.management.base import BaseCommand
from apps.content.models import HeroConfiguration, JournalArticle, FaqItem, MerchantStory, ProductItem
from apps.waitlist.models import WaitlistLead
from apps.chat.models import KnowledgeDocument
from apps.chat.ai_engine.router import index_knowledge_document


class Command(BaseCommand):
    help = 'Seeds initial Axoora platform data including CMS content, FAQs, articles, and sample leads.'

    def handle(self, *args, **options):
        self.stdout.write("Seeding Axoora initial platform data...")

        # 1. Hero Configuration
        hero = HeroConfiguration.get_or_create_config()
        self.stdout.write(self.style.SUCCESS("✓ Hero configuration seeded."))

        # 2. Journal Articles
        articles_data = [
            {
                'slug': 'designing-resilient-nibss-payment-rails',
                'category': 'Engineering',
                'title': 'Designing resilient NIBSS payment rails for intermittent networks',
                'summary': 'How our engineering team built idempotent retry mechanisms and offline-tolerant handshakes that settle transfers across erratic rural cellular signals.',
                'content': 'Nigeria’s electronic payment system relies heavily on NIP (NIBSS Instant Payment) protocols. In dense commercial hubs like Wuse Market or outdoor stalls, intermittent cellular coverage frequently causes dropouts midway through transaction requests. This article breaks down how Axoora implements cryptographic state preservation, dual-SIM network failover, and idempotent reconciliation workers to ensure zero double-debits.',
                'read_time': '6 min read',
                'author': 'Axoora Architecture Group',
                'published_date': 'September 2026',
            },
            {
                'slug': 'sharia-compliant-treasury-architecture',
                'category': 'Business',
                'title': 'The architecture of a true non-interest corporate treasury',
                'summary': 'A technical look at how we isolate deposits from speculative debt markets to guarantee 100% Sharia-compliant business banking and safe custody.',
                'content': 'Conventional fintech accounts often pool idle funds into debt-backed money market instruments. Axoora separates funds into dedicated sovereign custodial vaults governed by Sharia audit logs, ensuring no interest or riba is generated or accrued on customer accounts.',
                'read_time': '5 min read',
                'author': 'Finance & Compliance Guild',
                'published_date': 'August 2026',
            },
            {
                'slug': 'conversational-banking-llm-whatsapp',
                'category': 'Technology',
                'title': 'Bringing sovereign banking to WhatsApp through conversational AI',
                'summary': 'Why the future of African commerce isn’t inside another 100MB native app, but directly inside the messaging surface merchants already live in every day.',
                'content': 'Over 90% of Nigerian small businesses negotiate sales and close invoices on WhatsApp. We explain how Axoora AI operates natively within WhatsApp with multi-factor biometric session tokens and end-to-end encryption.',
                'read_time': '4 min read',
                'author': 'Axoora AI Research',
                'published_date': 'October 2026',
            },
            {
                'slug': 'practical-guide-retail-cashflow-abujan-markets',
                'category': 'Guides',
                'title': 'The practical guide to managing daily cashflow in bustling markets',
                'summary': 'Five actionable habits modern shop owners in Maitama, Utako, and Balogun use to automate staff reconciliations and stop inventory leaks.',
                'content': 'A comprehensive handbook for shop managers on separating personal cash from business cash using dedicated store NUBANs and dual-SIM Apex POS terminals.',
                'read_time': '8 min read',
                'author': 'Merchant Operations Team',
                'published_date': 'July 2026',
            },
        ]

        for item in articles_data:
            JournalArticle.objects.update_or_create(
                slug=item['slug'],
                defaults=item,
            )
        self.stdout.write(self.style.SUCCESS(f"✓ {len(articles_data)} Journal articles seeded."))

        # 3. Official 10 AXOORA AI FAQs (replaces legacy seed FAQs)
        faqs_data = [
            {
                'question': 'What is AXOORA AI?',
                'answer': 'AXOORA AI is your intelligent, AI-powered financial assistant that makes money management simple and affordable. You can chat naturally to send instant transfers, pay bills, track expenses, save smarter, access solar financing, get a global eSIM, or join group savings (Pay Circles)—all with transparent, competitive fees.',
                'category': 'General',
                'order': 1,
                'is_active': True,
            },
            {
                'question': 'Is AXOORA AI safe and secure?',
                'answer': 'Yes, AXOORA AI is highly secure. We protect your data and funds using bank-grade encryption on every transaction, biometric authentication (Face ID/fingerprint), and real-time AI-powered fraud detection. All banking services are provided in partnership with Rubies Microfinance Bank Limited, a CBN-licensed and NDIC-insured institution.',
                'category': 'Security',
                'order': 2,
                'is_active': True,
            },
            {
                'question': 'How do I save with AXOORA?',
                'answer': 'Our AI assistant makes saving easy with personalized insights, automations (like round-ups and scheduled transfers), goal suggestions, and lock options (time-based or amount-goal) to help you secure funds for milestones. For groups, you can create or join Pay Circles to save and track contributions transparently with friends, family, or colleagues.',
                'category': 'Savings & Ajo',
                'order': 3,
                'is_active': True,
            },
            {
                'question': 'Can I pay my bills on AXOORA?',
                'answer': 'Yes! You can pay all your bills instantly via chat commands or the bills menu. We support airtime and data top-ups (MTN, Airtel, Glo, 9mobile), electricity tokens (IKEDC, EKEDC, etc.), cable TV subscriptions (DSTV, GOTV, StarTimes), and other services with full transparency and no hidden fees.',
                'category': 'Sending Money',
                'order': 4,
                'is_active': True,
            },
            {
                'question': 'What are the transaction limits?',
                'answer': 'Limits are tier-based depending on your KYC level:\n• Tier 1 (Basic): Daily limit of ₦50,000\n• Tier 2 (Standard — BVN and NIN verified): Daily limit of ₦200,000\n• Tier 3 (Full KYC — including address verification): Daily limit of ₦5,000,000\nYou can upgrade your tier in the app by submitting your government-issued ID, BVN, and proof of address. Tier 3 customers may also request a higher single transfer limit by completing an in-app verification process.',
                'category': 'Account & Limits',
                'order': 5,
                'is_active': True,
            },
            {
                'question': 'How do automations work?',
                'answer': 'You can schedule recurring transfers, automated bill payments, or set up round-up savings. Simply choose your frequency, amount, and source account in the app or chat "Set up automation." You\'ll receive pre-execution notifications and can edit or pause any automation at any time.',
                'category': 'Sending Money',
                'order': 6,
                'is_active': True,
            },
            {
                'question': 'What currencies can I use?',
                'answer': 'AXOORA AI primarily supports Nigerian Naira (₦) for local transfers, bills, and wallets. For international travel, our built-in global eSIM feature allows you to buy high-speed travel data plans for over 190 countries using your Naira balance.',
                'category': 'General',
                'order': 7,
                'is_active': True,
            },
            {
                'question': 'Are there any hidden fees?',
                'answer': 'No, we believe in complete transparency. All transaction costs, transfer fees, applicable stamp duty, and bill payment charges are clearly displayed upfront before you confirm any payment, so you always know exactly what will be debited.',
                'category': 'Fees & Transfers',
                'order': 8,
                'is_active': True,
            },
            {
                'question': 'Can I use AXOORA for business?',
                'answer': 'Yes! You can apply to become an approved AXOORA Merchant directly in the app or by emailing support@axoora.ai. Once verified, you can accept secure payments from customers via @username or QR scan, and access a dedicated admin dashboard to manage sales, payouts, and analytics.',
                'category': 'Business',
                'order': 9,
                'is_active': True,
            },
            {
                'question': 'How do I get started?',
                'answer': 'Download the AXOORA AI app on iOS or Android, sign up with your phone number or email, and get your dedicated account number instantly. From there, you can start using all standard app features or chatting with the AI. To unlock higher transaction limits, complete identity verification (BVN, NIN, and proof of address) at your convenience.',
                'category': 'Account & Limits',
                'order': 10,
                'is_active': True,
            },
        ]

        official_questions = [item['question'] for item in faqs_data]
        FaqItem.objects.exclude(question__in=official_questions).delete()
        for item in faqs_data:
            FaqItem.objects.update_or_create(
                question=item['question'],
                defaults=item,
            )
        self.stdout.write(self.style.SUCCESS(f"✓ {len(faqs_data)} official FAQ items seeded."))

        # 4. Merchant Stories
        stories_data = [
            {
                'name': 'Hajia Fatima Al-Hassan',
                'role': 'Founder & Creative Director',
                'location': 'Maitama, Abuja',
                'quote': 'Before Axoora, separating my personal savings from textile inventory cash was a headache. Now, every payment into my shop NUBAN is accounted for instantly without network delays.',
                'stat_label': 'Monthly Turnover Settled',
                'stat_value': '₦18.4M+',
                'badge': 'Verified Luxury Retailer',
                'accent_color': '#10B981',
                'featured': True,
                'order': 1,
            },
            {
                'name': 'Chinedu Eze',
                'role': 'Wholesale Electronics Distributor',
                'location': 'Utako Market, Abuja',
                'quote': 'The dual-SIM on the Apex POS terminal is a game changer. During peak market hours when other networks hang, my terminal switches networks and prints receipts in 2 seconds.',
                'stat_label': 'Terminal Uptime Rate',
                'stat_value': '99.8%',
                'badge': 'High-Volume Agent',
                'accent_color': '#3B82F6',
                'featured': True,
                'order': 2,
            },
            {
                'name': 'Dr. Amina Bello',
                'role': 'Pediatric Clinic Administrator',
                'location': 'Wuse II, Abuja',
                'quote': 'Ethical, zero-interest custody for our clinic reserves gives our board complete peace of mind. Axoora is banking that respects our values.',
                'stat_label': 'Operational Peace of Mind',
                'stat_value': '100% Halal',
                'badge': 'Healthcare Partner',
                'accent_color': '#F59E0B',
                'featured': True,
                'order': 3,
            },
        ]

        for item in stories_data:
            MerchantStory.objects.update_or_create(
                name=item['name'],
                defaults=item,
            )
        self.stdout.write(self.style.SUCCESS(f"✓ {len(stories_data)} Merchant stories seeded."))

        # 5. Product Catalog
        products_data = [
            {
                'name': 'Axoora Personal Account',
                'category': 'personal',
                'headline': 'Zero Transfer Fee Personal Banking & WhatsApp AI',
                'fee_structure': '₦0 transfers forever',
                'status': 'active',
                'highlight': 'WhatsApp Concierge',
                'description': 'Smart personal banking with instant NIP transfers, virtual dollar cards, and non-interest Save & Earn pools.',
                'order': 1,
            },
            {
                'name': 'Shop Dedicated NUBAN',
                'category': 'business',
                'headline': 'Separate Store Money From Personal Life',
                'fee_structure': 'Transparent 0.2% cap',
                'status': 'active',
                'highlight': 'Sub-accounts for staff',
                'description': 'Dedicated business account for shops and merchants with multi-user permissions and automatic bookkeeping reconciliations.',
                'order': 2,
            },
            {
                'name': 'Axoora Apex 4G POS Terminal',
                'category': 'pos',
                'headline': 'Dual-SIM 4G Intelligent Payment Hardware',
                'fee_structure': 'Lowest industry MDR',
                'status': 'active',
                'highlight': 'Instant 0s Settlement',
                'description': 'High-speed touch terminal with dual active MTN + Airtel eSIM failover and instant audio receipt alerts.',
                'order': 3,
            },
            {
                'name': 'Murabaha Inventory Financing',
                'category': 'capital',
                'headline': 'Non-Interest Ethical Working Capital for Verified Merchants',
                'fee_structure': 'Cost-plus transparent markup',
                'status': 'beta',
                'highlight': '0% Riba Interest',
                'description': 'Asset-backed inventory funding based on real transactional velocity rather than predatory debt.',
                'order': 4,
            },
        ]

        for item in products_data:
            ProductItem.objects.update_or_create(
                name=item['name'],
                defaults=item,
            )
        self.stdout.write(self.style.SUCCESS(f"✓ {len(products_data)} Products seeded."))

        # 6. Sample Waitlist Leads for Testing
        sample_leads = [
            {
                'full_name': 'Ibrahim Musa',
                'whatsapp_number': '+2348031234567',
                'email': 'ibrahim.m@example.com',
                'city': 'Abuja',
                'state': 'FCT',
                'business_name': 'Al-Noor Textiles',
                'interest': 'business',
                'status': 'approved',
                'notes': 'Requested 2 Apex POS terminals for Maitama store.',
            },
            {
                'full_name': 'Ngozi Okeke',
                'whatsapp_number': '+2348129876543',
                'email': 'ngozi.o@example.com',
                'city': 'Lagos',
                'state': 'Lagos',
                'interest': 'personal',
                'status': 'new',
                'notes': 'Interested in virtual dollar card and Save & Earn.',
            },
            {
                'full_name': 'Kabir Usman',
                'whatsapp_number': '+2349051122334',
                'email': 'kabir.u@example.com',
                'city': 'Kano',
                'state': 'Kano',
                'interest': 'pos-agent',
                'status': 'contacted',
                'notes': 'Agent aggregator managing 15 neighborhood kiosks.',
            },
        ]

        for lead in sample_leads:
            WaitlistLead.objects.get_or_create(
                email=lead['email'],
                defaults=lead,
            )
        self.stdout.write(self.style.SUCCESS(f"✓ {len(sample_leads)} Sample waitlist leads seeded."))

        # 7. Public-Safe AI Knowledge Base Playbooks (auto-indexed for RAG)
        knowledge_docs = [
            {
                'slug': 'axoora-corporate-regulatory-standing',
                'title': 'Axoora Corporate & Regulatory Credentials',
                'category': 'security',
                'content': (
                    'AXOORA Financial Technologies Limited is incorporated in Nigeria under the Corporate Affairs Commission '
                    '(CAC Registration: RC 9375796). Originally incorporated in February 2026 and rebranded to AXOORA Financial '
                    'Technologies Ltd in April 2026, Axoora was built compliance-first from day one.\n\n'
                    'Verified public registrations and licences:\n'
                    '- CAC Registration: RC 9375796\n'
                    '- SCUML (AML/CFT Registration): SC 151515497\n'
                    '- NDPC (Nigeria Data Protection Commission): NDPC/DCP/14747\n'
                    '- FCT Money Lenders Licences: MLK/W22/157/2026 & MLK/W22/107/2026\n'
                    '- Regulated Banking Partner: Rubies Microfinance Bank Limited (CBN-licensed, NDIC-insured)\n\n'
                    'Headquarters: Suite 08 Block C, Cappador Mall. 85 Aguiyi Ironsi Street Maitama. Abuja. '
                    'Support Email: Support@axoora.ai | Official WhatsApp: 08138076729.'
                ),
                'is_active': True,
            },
            {
                'slug': 'axoora-vision-leadership-and-products',
                'title': 'Axoora Vision, Leadership & Product Ecosystem',
                'category': 'general',
                'content': (
                    "Vision: To build Africa's most trusted, Sharia-friendly digital bank for everyday people and businesses.\n\n"
                    'Management Team:\n'
                    '- Engr. Khalil Sagir Koki — Founder & CEO\n'
                    '- Salim Yakub Alhassan — Chief Technology Officer (CTO)\n'
                    '- Bamidele Olanrewaju Osunrinade — Head of Finance\n'
                    '- Pamela Ojiego — Chief Legal & Compliance\n'
                    '- Emmanuel Adindu — Product Manager\n'
                    '- Alice Olumide — Operations & Admin\n\n'
                    'Product Pillars:\n'
                    '- Personal & Axoora Lifestyle (Live): AI-powered banking, instant transfers, bills, Savings Spaces, Pay Circles, Automation Rules, cards, global eSIM, and Lifestyle bookings (flights, rides, events, hotels).\n'
                    '- Axoora Business & Sharia-Compliant Financing (Coming Soon): Dedicated SME accounts plus working capital and asset financing (including solar panels, hybrid energy systems, and equipment) structured via the right Sharia-compliant investment vehicle per transaction — strictly zero compound interest.\n'
                    '- POS & Aggregator Network (Coming Soon): Merchant & agent POS with aggregator fleet tools, sales-informed inventory financing, and a roadmap toward cardless biometric/fingerprint payments.\n'
                    '- Payday Finance (Coming Soon): Accessible salary-backed financing.'
                ),
                'is_active': True,
            },
        ]
        for kdoc in knowledge_docs:
            doc_obj, _ = KnowledgeDocument.objects.update_or_create(
                slug=kdoc['slug'],
                defaults=kdoc,
            )
            index_knowledge_document(doc_obj)
        self.stdout.write(self.style.SUCCESS(f"✓ {len(knowledge_docs)} AI Knowledge Base playbooks seeded & indexed."))
        self.stdout.write(self.style.SUCCESS("All Axoora initial platform data seeded successfully!"))
