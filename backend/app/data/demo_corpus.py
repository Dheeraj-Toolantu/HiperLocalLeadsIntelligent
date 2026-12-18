"""FICTIONAL demo dataset.

Every post, handle and URL below is invented to demonstrate product behaviour
in the pilot (Pune, interior design + a few other verticals). They are not real
people, real posts or real leads. URLs use reserved example domains.

Each item: (ref, hours_ago, signal_type, author_ref, text)
"""
from __future__ import annotations

FORUM = "https://community.example.org/t/"
LISTEN = "https://listening-provider.example.net/item/"

COMMUNITY_FORUM = [
    ("cf-1001", 5, "post", "flatowner_wk", "I recently purchased a flat in Wakad, Pune. Looking for a good interior designer."),
    ("cf-1002", 9, "post", "riya_homes", "Need an interior designer for my 2BHK flat in Baner, Pune. Budget around 8 lakh, want the work completed next month."),
    ("cf-1003", 14, "post", "newhome_kharadi", "Which modular kitchen provider is reliable in Kharadi? Comparing a few options for our 3BHK."),
    ("cf-1004", 20, "post", "amit_p", "What is the approximate cost for a 2BHK interior in Pune? Want a rough quotation for modular kitchen and wardrobes."),
    ("cf-1005", 26, "post", "curious_reno", "What should I consider before renovating? Thinking about redoing my home interiors sometime."),
    ("cf-1006", 30, "comment", "lurker_77", "Nice modular kitchen design, love the colours!"),
    ("cf-1007", 33, "post", "design_hub_jobs", "We are hiring interior designers for our Aundh studio. Freshers can apply. Jobs open now."),
    ("cf-1008", 40, "post", "diy_dan", "DIY tutorial: how to paint your wardrobe at home in 3 steps."),
    ("cf-1009", 44, "post", "sneha_k", "I live in Kothrud but need an interior designer for my new flat in Hinjewadi. Possession in two weeks, ASAP please suggest."),
    ("cf-1010", 50, "post", "prakash_v", "Looking for modular kitchen quotation for flat in Viman Nagar 411014. Budget Rs 3.5 lakh."),
    ("cf-1011", 55, "post", "homebuyer_x", "Can anyone suggest a good interior designer in Shivaji Nagar? Need full home interiors."),
    ("cf-1012", 60, "post", "pin_tester", "Need home renovation for my flat, PIN 411999. Please recommend a contractor."),
    ("cf-1013", 64, "post", "kitchen_quest", "Looking for modular kitchen designer for my flat in Baner 411057, want it done before Diwali."),
    ("cf-1014", 70, "post", "studio_spaces", "Our studio in Aundh offers turnkey interiors. Call us for a free consultation! 20% off this month."),
    ("cf-1015", 75, "post", "riya_homes", "Still looking for an interior designer for my 2BHK in Baner. Any recommendations? Budget 8 lakh."),
    ("cf-1016", 80, "post", "flatowner_wk2", "I recently purchased a flat in Wakad, Pune. Looking for a good interior designer!"),
    ("cf-1017", 90, "post", "manoj_s", "Planning home interiors for our villa in Bavdhan. Need someone for false ceiling, lighting and furniture within 6 weeks."),
    ("cf-1018", 100, "post", "pooja_r", "Is it worth getting modular kitchen vs carpenter made kitchen? Pros and cons please."),
    ("cf-1019", 110, "post", "office_move", "Searching for office interiors team for our 1800 sq ft office space in Magarpatta. Quote needed this month."),
    ("cf-1020", 120, "post", "nri_buyer", "Want to hire an interior designer for 3BHK apartment in Pimple Saudagar. Ready possession flat, budget 12 lakh."),
    ("cf-1021", 130, "post", "rahul_t", "Need interior designer in Pune for my new home. Recommendations welcome."),
    ("cf-1022", 140, "post", "home_mum", "Looking for wardrobe design and false ceiling for my flat in Andheri West, Mumbai."),
    ("cf-1023", 150, "post", "kp_resident", "Need an interior decorator for a 2BHK in Koregaon Park. Want to start next week."),
    ("cf-1024", 158, "post", "kharadi_new", "Recommend a home renovation contractor near Kharadi? Bathroom and kitchen renovation, budget 4 lakh."),
    ("cf-1025", 165, "comment", "random_user", "Following this thread for interior designer suggestions too."),
    ("cf-1026", 200, "post", "old_post", "Looking for interior designer for flat in Undri. Need it by March."),
    ("cf-1027", 260, "post", "wagholi_home", "Need modular kitchen for my new flat in Wagholi. Please suggest reliable vendors."),
    ("cf-1028", 12, "post", "ravet_family", "Looking for an interior designer for 3BHK flat in Ravet, Pune. Possession next month, budget ₹10 lakh."),
    ("cf-1029", 18, "post", "hadapsar_h", "How much does home renovation cost per sq ft in Hadapsar? Planning to renovate this year."),
    ("cf-1030", 22, "post", "chinchwad_c", "Need interior designer in Chinchwad for full home interiors of 2BHK. Urgent."),
    ("cf-1031", 36, "post", "travel_fan", "Looking for a 5 days Goa trip package for family of 4 in December."),
    ("cf-1032", 48, "post", "car_buyer_pn", "Which SUV dealer in Baner gives the best on-road price? Planning to buy next month."),
    ("cf-1033", 52, "post", "jee_parent", "Looking for JEE coaching classes near Kothrud for my son in class 11."),
    ("cf-1034", 58, "post", "factory_buyer", "Need supplier for 500 units of steel kitchen racks, quotation required. Delivery to Chinchwad."),
]

LICENSED_PROVIDER = [
    ("lp-2001", 4, "post", "lp_user_a", "Need an interior designer for my 3BHK in Kalyani Nagar. Budget 15 lakh, start within 2 weeks."),
    ("lp-2002", 11, "post", "lp_user_b", "Looking for modular kitchen and wardrobes for new flat in Balewadi, Pune."),
    ("lp-2003", 16, "post", "lp_user_c", "Anyone know a good interior designer near Aundh? Want home interiors for 2BHK."),
    ("lp-2004", 28, "engagement", "lp_user_d", "Liked a post about modular kitchen designs."),
    ("lp-2005", 34, "post", "lp_user_e", "What is the cost of full home interiors for 2BHK in Warje? Need a quotation."),
    ("lp-2006", 46, "post", "lp_user_f", "Planning home interiors for flat in Katraj. Looking for interior designer, budget 6 lakh."),
    ("lp-2007", 66, "post", "lp_user_g", "Need home renovation in Kondhwa, mainly painting and flooring. This weekend if possible."),
    ("lp-2008", 86, "post", "lp_user_h", "Looking for an interior designer for my flat in Powai, Mumbai."),
    ("lp-2009", 95, "post", "lp_user_i", "Comparing interior designer options in Yerawada - which interior company is better for 1BHK?"),
    ("lp-2010", 7, "post", "lp_user_j", "Need modular kitchen in Deccan for our old apartment. Quotation by next week please."),
    ("lp-2011", 125, "post", "lp_user_k", "Looking for interior designer in Pashan for 4BHK bungalow. Turnkey interiors needed."),
]

PUBLIC_QA_API = [
    ("qa-3001", 6, "post", "qa_user_1", "Looking for interior designer in Pimpri for a 1BHK. Budget 3 lakh."),
]

CLASSIFIEDS = [
    ("cl-4001", 3, "post", "cl_user_1", "Need interior work for shop in Hadapsar."),
]

CORPORA = {
    "community_forum": (COMMUNITY_FORUM, FORUM),
    "licensed_provider": (LICENSED_PROVIDER, LISTEN),
    "public_qa_api": (PUBLIC_QA_API, "https://qa-api.example.com/q/"),
    "classifieds": (CLASSIFIEDS, "https://classifieds.example.com/ad/"),
}
