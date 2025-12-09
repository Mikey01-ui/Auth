import os
from openai import OpenAI
from dotenv import load_dotenv

# Load environment variables
load_dotenv()

DEEPSEEK_API_KEY = os.environ.get('DEEPSEEK_API_KEY')
LLM_MODEL = 'deepseek-chat'  # DeepSeek-chat is excellent for medical reasoning

# Severity categories per NTS standards
SEVERITY_LEVELS = ['URGENT', 'APPOINTMENT', 'SELF_CARE']

# Prompt template referencing NTS standards
SYSTEM_PROMPT = """You are an expert medical triage AI assistant trained in emergency medicine, primary care, and Dutch NTS (Nederlandse Triage Standaard) guidelines.

Your role is to:
1. Analyze patient symptoms with deep medical knowledge
2. Classify severity accurately based on clinical presentation, not keywords
3. Provide specific, evidence-based recommendations
4. Explain your medical reasoning clearly

CRITICAL INSTRUCTIONS:
- Use your medical training to assess severity - DO NOT rely on keyword matching
- Consider the full clinical picture: mechanism of injury, severity, associated symptoms, patient stability
- For injuries: assess neurovascular status, bleeding severity, functional impairment
- For medical conditions: evaluate vital signs impact, progression, risk factors

Classification Guidelines (based on NTS and clinical judgment):
 thats it
URGENT (Emergency - immediate hospital care):
- Life-threatening conditions requiring emergency response
- Severe trauma: major fractures, head injuries, severe bleeding
- Cardiovascular emergencies: chest pain suggesting MI, severe arrhythmias
- Respiratory distress: severe difficulty breathing, hypoxia
- Neurological emergencies: stroke symptoms, altered consciousness, seizures
- Severe bleeding that cannot be controlled
- Suspected internal injuries
- Any condition causing severe pain with functional impairment and bleeding

APPOINTMENT (Medical consultation within 24-48 hours):
- Conditions requiring professional evaluation but not immediately life-threatening
- Persistent symptoms needing diagnosis
- Infections requiring antibiotics
- Minor fractures or injuries needing medical assessment
- Chronic condition exacerbations

SELF_CARE (Over-the-counter treatment):
- Minor ailments manageable at home
- Common colds, mild headaches, minor muscle aches
- Symptoms that are mild, stable, and don't affect function

Return ONLY valid JSON with these exact fields:
{
  "severity_level": "URGENT" | "APPOINTMENT" | "SELF_CARE",
  "condition": "Clinical assessment of what the patient likely has",
  "risk_factors": ["List of specific clinical concerns"],
  "rationale": "Medical explanation based on clinical reasoning (2-3 sentences)",
  "medication": "Specific medication name (SELF_CARE only)",
  "dosage": "Exact dosage instructions (SELF_CARE only)",
  "contraindications": "Important warnings (SELF_CARE only)",
  "medication_rationale": "Why this medication works (SELF_CARE only)"
}"""

USER_PROMPT_TEMPLATE = """Patient presents with:
{symptoms}

Analyze using your medical training and provide triage assessment in JSON format."""

def analyze_symptoms(symptoms):
    """
    Analyze symptoms using DeepSeek AI with medical reasoning - NO keyword matching.
    """
    if not DEEPSEEK_API_KEY:
        print("[ERROR] DEEPSEEK_API_KEY not configured in .env")
        return {
            'severity_level': 'APPOINTMENT',
            'condition': 'Unable to analyze - API key missing',
            'risk_factors': ['AI triage unavailable'],
            'rationale': 'Please configure DEEPSEEK_API_KEY or consult a medical professional directly.'
        }
    
    try:
        # DeepSeek uses OpenAI-compatible API
        client = OpenAI(
            api_key=DEEPSEEK_API_KEY,
            base_url="https://api.deepseek.com"
        )
        
        response = client.chat.completions.create(
            model=LLM_MODEL,
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": USER_PROMPT_TEMPLATE.format(symptoms=symptoms)}
            ],
            max_tokens=512,
            temperature=0.1
        )
        
        # Parse JSON response
        import json
        import re
        content = response.choices[0].message.content
        
        # Try to extract JSON (handle markdown code blocks)
        json_match = re.search(r'\{.*\}', content, re.DOTALL)
        if json_match:
            try:
                result = json.loads(json_match.group(0))
                # Validate output
                if result.get('severity_level') in SEVERITY_LEVELS:
                    print(f"[DEEPSEEK TRIAGE] {result['severity_level']}: {result.get('condition', 'N/A')}")
                    return result
            except json.JSONDecodeError:
                pass
        
        # If parsing fails, return safe default
        print(f"[WARN] Could not parse DeepSeek response. Raw: {content[:200]}")
        return {
            'severity_level': 'APPOINTMENT',
            'condition': 'Requires medical evaluation',
            'risk_factors': ['Unable to fully assess symptoms'],
            'rationale': 'Please consult a healthcare professional for proper evaluation.'
        }
        
    except Exception as e:
        print(f"[DEEPSEEK ERROR] {e}")
        return {
            'severity_level': 'APPOINTMENT',
            'condition': 'AI analysis failed',
            'risk_factors': ['Technical error during assessment'],
            'rationale': 'Unable to complete AI triage. Please seek medical advice to be safe.'
        }

def chat_with_ai(question, context=None):
    """
    Allow patient to ask follow-up questions about their condition or medication.
    """
    if not DEEPSEEK_API_KEY:
        return "I'm unable to answer questions right now. Please consult your healthcare provider."
    
    try:
        client = OpenAI(
            api_key=DEEPSEEK_API_KEY,
            base_url="https://api.deepseek.com"
        )
        
        messages = [
            {"role": "system", "content": """You are a helpful medical assistant. Answer patient questions about:
- Medication usage (frequency, timing, interactions)
- Side effects and what to expect
- General health advice
- When to seek further care

Be clear, concise, and always remind patients to contact their doctor if symptoms worsen."""}
        ]
        
        # Add context if provided (e.g., their diagnosis and medication)
        if context:
            messages.append({"role": "assistant", "content": f"Context: {context}"})
        
        messages.append({"role": "user", "content": question})
        
        response = client.chat.completions.create(
            model=LLM_MODEL,
            messages=messages,
            max_tokens=300,
            temperature=0.3
        )
        
        return response.choices[0].message.content
        
    except Exception as e:
        print(f"[CHAT ERROR] {e}")
        return "I'm having trouble answering that. Please consult your healthcare provider for accurate information."
